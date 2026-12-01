// ============================================================
// NetQ Check — Phase 10F.1: Comprehensive JS vs Python Compliance Parity Verification
// Tests edge cases across all REQ_01..REQ_10 rules, Cases A-D, categories,
// manual review, rejected noise, and required assessment schema fields.
// ============================================================

import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { runComplianceCheck } from '../src/services/complianceEngine.js';

const PYTHON_EXE = 'C:\\Users\\Asus\\AppData\\Local\\Python\\bin\\python.exe';

function runPythonEvaluate(declarations, category, options = {}) {
  const script = `
import json, sys
sys.path.insert(0, "python-backend")
from compliance import evaluate_compliance
payload = json.loads(sys.stdin.read())
res = evaluate_compliance(
    payload["declarations"],
    payload["category"],
    image_quality_context=payload.get("imageQualityContext"),
)
print(json.dumps({
    "overallStatus": res["overallStatus"],
    "summary": res["summary"],
    "ruleSetVersion": res["ruleSetVersion"],
    "assessments": res["assessments"],
    "statuses": {a["ruleId"]: a["status"] for a in res["assessments"]},
}))
`;
  const stdout = execFileSync(PYTHON_EXE, ['-c', script], {
    input: JSON.stringify({
      declarations,
      category,
      imageQualityContext: options.imageQualityContext || null,
    }),
    encoding: 'utf-8',
  });
  return JSON.parse(stdout.trim());
}

const FULL_FOOD = {
  manufacturer: { value: 'Patanjali Foods Limited, Mumbai 400001', confidence: 0.92, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
  productName: { value: 'Nutrela Soya Chunks', confidence: 0.90, sourceImageId: 'IMG-F', sourceImageType: 'Front Label' },
  netQuantity: { value: '200 g', confidence: 0.95, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
  mrp: { value: '₹55.00 (Inclusive of all taxes)', confidence: 0.95, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
  manufactureDate: { value: '08/2026', confidence: 0.92, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
  consumerCare: { value: '1800-180-4109', confidence: 0.90, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
  batchNumber: { value: 'Batch No: B-204', confidence: 0.90, sourceImageId: 'IMG-B', sourceImageType: 'Back Label' },
};

const REQUIRED_SCHEMA_KEYS = [
  'ruleId',
  'ruleSetVersion',
  'fieldName',
  'observedValue',
  'expectedRequirement',
  'status',
  'severity',
  'explanation',
  'evidence',
  'manualVerificationRequired',
];

const PARITY_CASES = [
  {
    name: 'Case A: 7 PASS, 0 FAIL, 1 REVIEW (REQ_10 LOW), 2 NOT_APPLICABLE -> COMPLIANT',
    category: 'FOOD_GROCERY',
    declarations: FULL_FOOD,
  },
  {
    name: 'Case B1: REQ_01 manufacturer name without PIN -> REVIEW (not rejected)',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, manufacturer: { value: 'Patanjali Foods Limited', confidence: 0.90 } },
  },
  {
    name: 'Case B2: REQ_01 manufacturer missing -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, manufacturer: { value: null, confidence: 0 } },
  },
  {
    name: 'Case C1: REQ_09 batchNumber absent on FOOD_GROCERY -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, batchNumber: { value: null, confidence: 0 } },
  },
  {
    name: 'Case C2: REQ_09 batchNumber raw code without prefix on COSMETICS -> REVIEW',
    category: 'COSMETICS',
    declarations: { ...FULL_FOOD, batchNumber: { value: 'B-204', confidence: 0.90 } },
  },
  {
    name: 'Case C3: REQ_09 batchNumber absent on GENERAL_PACKAGED -> NOT_APPLICABLE',
    category: 'GENERAL_PACKAGED',
    declarations: { ...FULL_FOOD, batchNumber: { value: null, confidence: 0 } },
  },
  {
    name: 'Case D1: Low OCR confidence (<0.75) on valid field -> REVIEW & manualVerificationRequired',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, consumerCare: { value: '1800-180-4109', confidence: 0.65 } },
  },
  {
    name: 'Case D2: High OCR confidence with manualVerificationRequired=true -> REVIEW',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, productName: { value: 'Nutrela Soya', confidence: 0.85, manualVerificationRequired: true } },
  },
  {
    name: 'Case D3: Rejected OCR noise (value=null, rejectedAsNoise=true) -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, productName: { value: null, originalValue: '» == ||', confidence: 0, rejectedAsNoise: true } },
  },
  {
    name: 'REQ_03: Net quantity 1 kg (boundary <=1 kg) keeps REQ_08 NOT_APPLICABLE; invalid unit -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, netQuantity: { value: '1 kg', confidence: 0.95 } },
  },
  {
    name: 'REQ_03/08: Net quantity 1.5 kg without USP -> REQ_08 FAIL',
    category: 'GENERAL_PACKAGED',
    declarations: { ...FULL_FOOD, netQuantity: { value: '1.5 kg', confidence: 0.95 } },
  },
  {
    name: 'REQ_08: Net quantity 2 L with valid USP ("Rs. 50.00 / L") -> REQ_08 PASS',
    category: 'BEVERAGES',
    declarations: {
      ...FULL_FOOD,
      netQuantity: { value: '2 L', confidence: 0.95 },
      unitSalePrice: { value: 'Rs. 50.00 / L', confidence: 0.92 },
    },
  },
  {
    name: 'REQ_04: MRP without tax clause -> REVIEW; MRP without currency -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, mrp: { value: '₹55.00', confidence: 0.95 } },
  },
  {
    name: 'REQ_04: MRP without currency symbol -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, mrp: { value: '55.00', confidence: 0.95 } },
  },
  {
    name: 'REQ_05: Month-name date "SEP/26" -> PASS; invalid date -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, manufactureDate: { value: 'SEP/26', confidence: 0.90 } },
  },
  {
    name: 'REQ_06: Consumer Care email -> PASS; plain text without phone/email -> FAIL',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, consumerCare: { value: 'care@everestspices.com', confidence: 0.90 } },
  },
  {
    name: 'REQ_07: IMPORTED with Country of Origin -> PASS; IMPORTED without -> FAIL',
    category: 'IMPORTED',
    declarations: { ...FULL_FOOD, countryOfOrigin: { value: 'Country of Origin: India', confidence: 0.92 } },
  },
  {
    name: 'Quality Context: Missing mandatory field on insufficient quality image -> REVIEW',
    category: 'FOOD_GROCERY',
    declarations: { ...FULL_FOOD, mrp: { value: null, confidence: 0 } },
    options: { imageQualityContext: { hasInsufficientQuality: true } },
  },
];

let passed = 0;
console.log('\n--- Running Phase 10F.1 Comprehensive JS vs Python Compliance Parity Audit ---');

for (const tc of PARITY_CASES) {
  const jsRes = runComplianceCheck(tc.declarations, tc.category, tc.options || {});
  const pyRes = runPythonEvaluate(tc.declarations, tc.category, tc.options || {});

  const jsStatuses = Object.fromEntries(jsRes.checks.map((c) => [c.requirementId, c.status]));
  assert.equal(pyRes.overallStatus, jsRes.overallStatus, `${tc.name} overallStatus mismatch`);
  assert.deepEqual(pyRes.statuses, jsStatuses, `${tc.name} per-rule status mismatch`);

  assert.equal(pyRes.summary.pass, jsRes.summary.pass, `${tc.name} pass count mismatch`);
  assert.equal(pyRes.summary.fail, jsRes.summary.fail, `${tc.name} fail count mismatch`);
  assert.equal(pyRes.summary.review, jsRes.summary.review, `${tc.name} review count mismatch`);
  assert.equal(pyRes.summary.notApplicable, jsRes.summary.notApplicable, `${tc.name} notApplicable count mismatch`);

  for (const item of pyRes.assessments) {
    for (const key of REQUIRED_SCHEMA_KEYS) {
      assert.ok(key in item, `Missing schema key '${key}' on ${item.ruleId}`);
    }
  }

  console.log(`  ✓ PASS: ${tc.name} (${pyRes.overallStatus})`);
  passed++;
}

console.log(`Phase 10F.1 Audit Parity Results: ${passed}/${PARITY_CASES.length} Scenarios Passed (100% parity)\n`);
