"""End-to-end regression tests for review, calibration and editable export."""
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw
from openpyxl import load_workbook

import app as backend
from auth_service import DEMO_PERSONAS, issue_session_token, ensure_seed_users
from database.db import DatabaseManager
from inspection_extensions import _region_metrics


class InspectionExtensionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"NETQ_DB_PATH":str(Path(self.temp.name)/"db.sqlite3"),
            "NETQ_UPLOADS_DIR":str(Path(self.temp.name)/"images"),"NETQ_ENABLE_DEMO_AUTH":"false"})
        self.env.start(); self.addCleanup(self.env.stop)
        db=DatabaseManager(os.environ["NETQ_DB_PATH"]);db.initialize();ensure_seed_users(db)
        self.client=backend.app.test_client()
        self.other=backend.app.test_client()
        self.supervisor=backend.app.test_client()
        for client,email in ((self.client,"first@example.test"),(self.other,"second@example.test")):
            resp=client.post("/api/auth/register",json={"email":email,"name":"Tester","password":"SecurePassword1!"})
            self.assertEqual(resp.status_code,201,resp.get_json())
            resp=client.post("/api/auth/login",json={"email":email,"password":"SecurePassword1!"})
            self.assertEqual(resp.status_code,200,resp.get_json())
        persona=DEMO_PERSONAS["SUPERVISOR"]
        self.auth={"Authorization":"Bearer "+issue_session_token({**persona,"role":"SUPERVISOR"})}
        d={"productName":{"value":"Test label","originalValue":"Test label","confidence":.99,"status":"DETECTED",
              "sourceImageId":"IMG-A","imageRegion":{"x":5,"y":10,"width":70,"height":10,"isRealCoordinate":True,"matchedLineCount":1}},
           "mrp":{"value":"25","originalValue":"MRP 25","confidence":.95,"status":"DETECTED","sourceImageId":"IMG-A"}}
        image=Image.new("RGB",(500,400),"white")
        draw=ImageDraw.Draw(image);draw.rectangle((30,45,200,70),fill="black")
        stream=io.BytesIO();image.save(stream,format="PNG");stream.seek(0)
        meta={"scan":{"scanId":"SCAN-EXT","category":"FOOD_GROCERY"},
              "product":{"productId":"PRD-EXT","name":"Test label","category":"FOOD_GROCERY"},
              "images":[{"imageId":"IMG-A","imageType":"Front Label","fileName":"label.png","width":500,"height":400}],
              "declarations":d}
        resp=self.client.post("/api/inspections",data={"metadata":json.dumps(meta),
              "image_IMG-A":(stream,"label.png","image/png")},content_type="multipart/form-data")
        self.assertEqual(resp.status_code,201,resp.get_json())
        self.id=resp.get_json()["assessment"]["assessmentId"]
        self.img_id=resp.get_json()["images"][0]["imageId"]
        self.path=f"/api/inspections/{self.id}"

    def test_readability_calibration_persisted_and_scoped(self):
        response=self.client.get(self.path+"/readability")
        self.assertEqual(response.status_code,200)
        measurements={r["field"]:r for r in response.get_json()["measurements"]}
        self.assertEqual(measurements["productName"]["heightPx"],40)
        self.assertIsNone(measurements["productName"]["estimatedRegionMm"])
        self.assertEqual(self.other.get(self.path+"/readability").status_code,403)
        for px in (0,401,"NaN"):
            self.assertEqual(self.client.put(self.path+"/calibration",json={"imageId":self.img_id,"referencePixels":px,"referenceMm":10}).status_code,400)
        response=self.client.put(self.path+"/calibration",json={"imageId":self.img_id,"referencePixels":100,"referenceMm":10})
        self.assertEqual(response.status_code,200,response.get_json())
        again=self.client.get(self.path+"/readability").get_json()
        row=next(r for r in again["measurements"] if r["field"]=="productName")
        self.assertEqual(row["estimatedRegionMm"],4)
        self.assertEqual(self.other.put(self.path+"/calibration",json={}).status_code,403)

    def test_followup_permissions_audit_and_dashboard(self):
        response=self.client.patch(self.path+"/followup",json={"status":"OPEN","remarks":"Check missing declarations"})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(self.client.patch(self.path+"/followup",json={"status":"RESOLVED","remarks":"Attempt"}).status_code,403)
        self.assertEqual(self.other.get(self.path+"/followup").status_code,403)
        response=self.supervisor.patch(self.path+"/followup",json={"status":"UNDER_REVIEW","remarks":"Review label"},headers=self.auth)
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(self.client.get(self.path+"/followup").get_json()["followup"]["status"],"UNDER_REVIEW")
        self.assertEqual(self.client.get("/api/dashboard").get_json()["followupCounts"]["UNDER_REVIEW"],1)
        self.assertEqual(self.other.get("/api/dashboard").get_json()["followupCounts"]["UNDER_REVIEW"],0)
        logs=self.supervisor.get("/api/audit-logs",headers=self.auth).get_json()["logs"]
        self.assertTrue(any(log["action"]=="FOLLOWUP_UPDATED" for log in logs))

    def test_editable_exports_with_photos_and_authorization(self):
        for fmt,main in (("docx","word/document.xml"),("xlsx","xl/workbook.xml")):
            self.assertEqual(self.other.post(self.path+"/export/"+fmt).status_code,403)
            r=self.client.post(self.path+"/export/"+fmt)
            self.assertEqual(r.status_code,200,r.get_json())
            self.assertIn("attachment",r.headers["Content-Disposition"])
            with zipfile.ZipFile(io.BytesIO(r.data)) as z:
                self.assertIn(main,z.namelist())
                self.assertTrue(any("/media/" in name for name in z.namelist()))
            if fmt=="xlsx":
                workbook=load_workbook(io.BytesIO(r.data))
                self.assertIn("Readability screening",workbook.sheetnames)
                self.assertIn("Photographs",workbook.sheetnames)
                self.assertFalse(any(c.data_type=="f" for ws in workbook for row in ws for c in row))
        data=self.client.get("/api/reports").get_json()
        self.assertEqual(data["generatedCount"],2)

    def test_client_cannot_forge_assessment(self):
        result=self.client.post("/api/inspections", json={"scan":{"scanId":"SCAN-FORGED","category":"FOOD_GROCERY"},
            "declarations":{}, "assessment":{"assessmentId":"ASM-FORGED","overallStatus":"COMPLIANT","complianceScore":100,"checks":[]}})
        self.assertEqual(result.status_code,201,result.get_json())
        self.assertNotEqual(result.get_json()["assessment"]["overallStatus"],"COMPLIANT")
        self.assertNotEqual(result.get_json()["assessment"]["complianceScore"],100)

    def test_untrusted_origin_blocked_and_blank_measurement_never_certified(self):
        r=self.client.patch(self.path+"/followup",json={"status":"OPEN","remarks":"Bad origin"},
                            headers={"Origin":"https://untrusted.example"})
        self.assertEqual(r.status_code,403)
        metrics=_region_metrics(np.zeros((100,100),np.uint8),{"x":1,"y":1,"width":30,"height":10},.1)
        self.assertEqual(metrics["readability"],"NEEDS_REVIEW")
        self.assertIsNone(metrics["estimatedRegionMm"])
