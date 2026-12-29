import { useEffect, useState } from 'react';
import { Ruler, ClipboardList, Download } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import Button from '../ui/Button';
import {
  downloadEditableInspection, fetchInspectionFollowup, fetchInspectionDetailFromSQLite,
  fetchReadability, saveInspectionFollowup, saveReadabilityCalibration, resolveBackendImageUrl,
} from '../../services/compliance/pythonComplianceService';
import toast from 'react-hot-toast';

const STATUSES = ['OPEN','UNDER_REVIEW','CORRECTIVE_ACTION_REQUIRED','RESOLVED'];
const statusLabel = (s) => (s || 'Not opened').replaceAll('_', ' ');
const display = (v) => v == null ? '—' : v;

export function EditableExportButtons({ targetId, onComplete }) {
  const [busy, setBusy] = useState('');
  async function download(fmt) {
    setBusy(fmt);
    try {
      await downloadEditableInspection(targetId, fmt);
      toast.success(`${fmt.toUpperCase()} report exported`);
      onComplete?.();
    } catch (error) { toast.error(error.message || 'Export failed'); }
    finally { setBusy(''); }
  }
  return <div className="flex flex-wrap gap-2">
    {['docx','xlsx'].map(fmt => <Button key={fmt} size="sm" variant="secondary" icon={Download}
      loading={busy===fmt} disabled={!!busy} onClick={()=>download(fmt)}>{fmt.toUpperCase()}</Button>)}
  </div>;
}

export default function InspectionReviewPanel({ targetId, overallStatus }) {
  const { user } = useAuth();
  const [followup, setFollowup] = useState(null);
  const [followupLoaded, setFollowupLoaded] = useState(false);
  const [status, setStatus] = useState('OPEN');
  const [remarks, setRemarks] = useState('');
  const [saving, setSaving] = useState(false);
  const [followupError, setFollowupError] = useState('');
  const [analysis, setAnalysis] = useState(null);
  const [images, setImages] = useState([]);
  const [imageId, setImageId] = useState('');
  const [pixels, setPixels] = useState('');
  const [mm, setMm] = useState('');
  const [points, setPoints] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active=true;
    setFollowupLoaded(false); setFollowupError('');
    fetchInspectionFollowup(targetId).then(data => {
      if (!active) return;
      setFollowup(data.followup); setStatus(data.followup?.status || 'OPEN'); setRemarks(data.followup?.remarks || '');
      setFollowupLoaded(true);
    }).catch(error => { if(active) setFollowupError(error.message); });
    return () => { active=false; };
  }, [targetId]);

  async function analyze() {
    setBusy(true); setError('');
    try {
      const [data, detail] = await Promise.all([fetchReadability(targetId), fetchInspectionDetailFromSQLite(targetId)]);
      setAnalysis(data); setImages(detail.images || []);
      const first = detail.images?.[0]?.imageId || '';
      setImageId(first); setPoints([]);
      setPixels(data.calibrations?.[first]?.reference_pixels || ''); setMm(data.calibrations?.[first]?.reference_mm || '');
    } catch(error) { setError(error.message); }
    finally { setBusy(false); }
  }
  async function saveCalibration(e) {
    e.preventDefault(); setBusy(true); setError('');
    try {
      const data=await saveReadabilityCalibration(targetId,{imageId,referencePixels:Number(pixels),referenceMm:Number(mm)});
      setAnalysis(data); toast.success('Image calibration saved');
    } catch(error) { setError(error.message); }
    finally { setBusy(false); }
  }
  async function saveFollowup(e) {
    e.preventDefault(); setSaving(true); setFollowupError('');
    try {
      const data=await saveInspectionFollowup(targetId,{status,remarks});
      setFollowup(data.followup);setStatus(data.followup.status);setRemarks(data.followup.remarks);
      toast.success('Follow-up saved');
    } catch(error) { setFollowupError(error.message); }
    finally { setSaving(false); }
  }

  const selected=images.find(image=>image.imageId===imageId);
  const mayEdit=followupLoaded && (followup ? ['SUPERVISOR','ADMIN'].includes(user?.role) : overallStatus!=='COMPLIANT');
  return <div className="space-y-4">
    <section className="card space-y-3">
      <div className="flex flex-wrap gap-3 items-center justify-between">
        <div><h2 className="font-bold text-base flex items-center gap-2"><Ruler className="w-4 h-4 text-[#0F766E]"/> Label size & readability</h2>
        <p className="text-xs text-[var(--text-secondary)] mt-1">Measured OCR regions, local contrast and sharpness; physical size requires a reference.</p></div>
        <Button size="sm" variant="secondary" loading={busy} onClick={analyze}>{analysis?'Recalculate':'Analyze evidence'}</Button>
      </div>
      {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
      {analysis && <>
        <p className="text-xs text-[var(--text-secondary)]">{analysis.disclaimer}</p>
        {images.length>0 && <form onSubmit={saveCalibration} className="border border-[var(--color-border)] rounded-lg p-3 space-y-3">
          <h3 className="text-sm font-semibold">Reference calibration (optional)</h3>
          <label className="block text-xs">Evidence image<select className="form-input mt-1" value={imageId}
            onChange={e=>{const id=e.target.value;setImageId(id);setPoints([]);setPixels(analysis.calibrations?.[id]?.reference_pixels||'');setMm(analysis.calibrations?.[id]?.reference_mm||'');}}>
            {images.map(i=><option key={i.imageId} value={i.imageId}>{i.imageType} · {i.fileName}</option>)}</select></label>
          <p className="text-xs text-[var(--text-secondary)]">Use a vertical reference ruler visible on the same flat label plane. Click its two endpoints in the original photo or enter the measured vertical pixel distance. Do not calibrate a ruler at a different distance or an angled label.</p>
          {selected?.url && <div className="relative inline-block max-w-full">
            <img className="max-w-full max-h-64 w-auto h-auto cursor-crosshair rounded-md" alt="Calibration evidence; select vertical ruler endpoints"
              src={resolveBackendImageUrl(selected.url)} onClick={e=>{
                const rect=e.currentTarget.getBoundingClientRect();
                const y=Math.max(0,Math.min(1,(e.clientY-rect.top)/rect.height));
                const x=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width));
                if(points.length!==1){setPoints([{x,y}]);setPixels('');}
                else{setPoints([points[0],{x,y}]);setPixels(Math.round(Math.abs(y-points[0].y)*e.currentTarget.naturalHeight));}
              }}/>
            {points.map((p,i)=><span key={i} className="absolute w-3 h-3 bg-red-600 border-2 border-white rounded-full pointer-events-none" style={{left:`${p.x*100}%`,top:`${p.y*100}%`,transform:'translate(-50%, -50%)'}}/>)}
          </div>}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs">Vertical reference length (pixels)<input required min="10" type="number" step="any" value={pixels} onChange={e=>setPixels(e.target.value)} className="form-input mt-1"/></label>
            <label className="text-xs">Actual reference length (mm)<input required min=".1" max="10000" type="number" step="any" value={mm} onChange={e=>setMm(e.target.value)} className="form-input mt-1"/></label>
          </div>
          <Button size="sm" type="submit" loading={busy}>Save calibration</Button>
        </form>}
        <div className="overflow-x-auto">
          <table className="data-table w-full text-xs">
            <thead><tr><th>Declaration</th><th>Region px</th><th>Region mm (est.)</th><th>Contrast / sharpness</th><th>Readability</th></tr></thead>
            <tbody>{analysis.measurements.map(m=><tr key={m.field}><td className="font-medium">{m.field}</td><td>{display(m.heightPx)}</td>
              <td>{display(m.estimatedRegionMm)}</td><td>{display(m.contrastSpread)} / {display(m.sharpness)}</td>
              <td><span className={m.readability==='READABLE_SCREENING'?'text-emerald-600':'text-amber-600'}>{m.readability==='READABLE_SCREENING'?'Readable (screening)':'Review required'}</span>
                <div className="text-[10px] text-[var(--text-secondary)] mt-1">{m.flags.join('; ')}</div>
              </td></tr>)}</tbody>
          </table>
        </div>
      </>}
    </section>
    <section className="card space-y-3">
      <h2 className="font-bold text-base flex items-center gap-2"><ClipboardList className="w-4 h-4 text-[#0F766E]"/> Violation follow-up</h2>
      <p className="text-xs text-[var(--text-secondary)]">Track administrative follow-up separately from automated compliance. All changes are recorded in the audit log.</p>
      <p className="text-sm font-semibold">Status: {followupLoaded?statusLabel(followup?.status):'Loading…'}</p>
      {followup?.updatedAt && <p className="text-xs text-[var(--text-secondary)]">Last updated: {new Date(followup.updatedAt).toLocaleString()} · {followup.remarks}</p>}
      {followupError && <p role="alert" className="text-xs text-red-600">{followupError}</p>}
      {mayEdit && <form onSubmit={saveFollowup} className="space-y-3">
        <label className="block text-xs">Follow-up status<select value={status} onChange={e=>setStatus(e.target.value)} className="form-input mt-1">
          {(followup?STATUSES:['OPEN']).map(s=><option key={s} value={s}>{statusLabel(s)}</option>)}</select></label>
        <label className="block text-xs">Officer remarks<textarea value={remarks} onChange={e=>setRemarks(e.target.value)} required maxLength={2000} rows={3} className="form-input mt-1"/></label>
        <Button size="sm" type="submit" loading={saving}>{followup?'Update follow-up':'Open follow-up'}</Button>
      </form>}
      {followupLoaded&&!mayEdit&&followup&&<p className="text-xs text-[var(--text-secondary)]">Status updates require Supervisor or Administrator access.</p>}
    </section>
  </div>;
}
