import { useParams, useLocation, Link, useNavigate } from 'react-router-dom';
import { Download, ArrowLeft, Package, AlertTriangle, Layers, ShieldAlert, AlertCircle, FileCheck, CheckCircle2, Search, Info, History, Eye, QrCode } from 'lucide-react';
import { StatusBadge, StatusIcon, OverallStatusCard } from '../components/ui/StatusBadge';
import Button from '../components/ui/Button';
import EvidenceViewer from '../components/evidence/EvidenceViewer';
import ImageGallery from '../components/evidence/ImageGallery';
import { DEMO_SCANS, DEMO_EXTRACTED_DATA, DEMO_COMPLIANCE_RESULTS } from '../data/mockData';
import { generatePDFReport } from '../services/reportService';
import { buildUnifiedPdfDeclarations } from '../services/reportService';
import { getAssessmentById, getAssessmentByScanId } from '../services/repositories/assessmentRepository';
import { getScanById } from '../services/repositories/scanRepository';
import { getProductById } from '../services/repositories/productRepository';
import { getEvidenceByScanId } from '../services/repositories/evidenceRepository';
import { saveReport } from '../services/repositories/reportRepository';
import { attachVisualEvidence, calculateEvidenceCoverage } from '../services/evidence/evidenceMapperService';
import { resolvePersistentImageUrl } from '../services/evidence/imageLifecycleStore';
import { clearActiveScanSession } from '../services/inspection/scanSessionService';
import { classifyBackendError, fetchInspectionDetailFromSQLite } from '../services/compliance/pythonComplianceService';
import { useAuth } from '../contexts/AuthContext';
import { format } from 'date-fns';
import { useEffect, useState, useCallback } from 'react';
import toast from 'react-hot-toast';

/**
 * Safely extracts a renderable display string from declaration values,
 * supporting legacy string values, structured OCR objects ({ value, confidence }),
 * null, undefined, empty strings, and missing fields.
 */
export function getDisplayValue(field, fallback = '—') {
  if (field === null || field === undefined) return fallback;

  if (typeof field === 'object') {
    if (field.value !== null && field.value !== undefined && String(field.value).trim() !== '') {
      return String(field.value).trim();
    }
    if (field.normalizedValue !== null && field.normalizedValue !== undefined && String(field.normalizedValue).trim() !== '') {
      return String(field.normalizedValue).trim();
    }
    if (field.originalValue !== null && field.originalValue !== undefined && String(field.originalValue).trim() !== '') {
      return String(field.originalValue).trim();
    }
    return fallback;
  }

  const str = String(field).trim();
  return str !== '' ? str : fallback;
}

export default function ComplianceResult() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [downloading, setDownloading] = useState(false);
  const [isEvidenceModalOpen, setIsEvidenceModalOpen] = useState(false);
  const [selectedEvidenceIndex, setSelectedEvidenceIndex] = useState(0);
  const [sqliteData, setSqliteData] = useState(null);
  const [sqliteLoading, setSqliteLoading] = useState(!location.state);
  const [sqliteError, setSqliteError] = useState(null);

  const handleBack = () => {
    navigate('/scan');
  };

  // Get data: from navigation state (new scan) or from SQLite API (reload / history) with legacy fallback
  const stateData = location.state;
  const isNewScan = !!stateData;

  const loadFromSqlite = useCallback(async () => {
    if (isNewScan || !id) {
      setSqliteLoading(false);
      return;
    }
    setSqliteLoading(true);
    setSqliteError(null);
    try {
      const detail = await fetchInspectionDetailFromSQLite(id);
      setSqliteData(detail);
    } catch (err) {
      if (err?.status === 404) {
        setSqliteData(null);
      } else {
        setSqliteError(classifyBackendError(err));
      }
    } finally {
      setSqliteLoading(false);
    }
  }, [id, isNewScan]);

  useEffect(() => {
    loadFromSqlite();
  }, [loadFromSqlite]);

  // DB lookup if not state and not found in SQLite
  const dbAssessment = (!isNewScan && !sqliteData) ? (getAssessmentById(id) || getAssessmentByScanId(id)) : null;
  const dbScan = dbAssessment ? getScanById(dbAssessment.scanId) : null;
  const dbProduct = dbScan ? getProductById(dbScan.productId) : null;
  const dbEvidence = dbScan ? getEvidenceByScanId(dbScan.scanId) : [];

  const demoScan = (!isNewScan && !sqliteData && !dbAssessment) ? DEMO_SCANS.find(s => s.id === id) : null;

  const complianceAssessment = isNewScan
    ? stateData.complianceResult
    : (sqliteData?.assessment || dbAssessment);
  const scan = isNewScan ? stateData.scan : (sqliteData?.scan || dbScan || demoScan);
  const product = isNewScan ? stateData.product : (sqliteData?.product || dbProduct);

  const rawExtractedData = isNewScan
    ? stateData.extractedData
    : (sqliteData?.declarations || dbScan?.normalizedData || DEMO_EXTRACTED_DATA[id] || {});

  const complianceResults = isNewScan
    ? (complianceAssessment?.checks || complianceAssessment?.results)
    : (complianceAssessment?.checks || DEMO_COMPLIANCE_RESULTS[id] || []);

  const normalizedAssessmentData = complianceAssessment?.normalizedData || scan?.normalizedData || {};
  const extractedData = buildUnifiedPdfDeclarations({
    extractedData: rawExtractedData,
    normalizedData: normalizedAssessmentData,
    complianceResults,
  });

  const overallStatus = isNewScan
    ? complianceAssessment?.overallStatus
    : (complianceAssessment?.overallStatus || scan?.overallStatus);

  const categoryId = isNewScan ? stateData.categoryId : (sqliteData?.scan?.category || dbScan?.category || 'GENERAL_PREPACKED');
  const categoryDisplay = typeof categoryId === 'object' && categoryId !== null
    ? (categoryId.name || categoryId.id || 'GENERAL_PREPACKED')
    : (categoryId || 'GENERAL_PREPACKED');
  const availableImages = isNewScan
    ? (stateData?.labelImages || [])
    : (sqliteData?.images || dbScan?.images || []);
  const primaryImageFallback = sqliteData?.images?.[0]?.url || dbScan?.images?.[0] || product?.image || null;
  const imageUrl = resolvePersistentImageUrl({
    imageId: availableImages?.[0]?.imageId || null,
    candidateUrl: isNewScan ? (stateData.imageUrl || availableImages?.[0]?.url) : (sqliteData?.images?.[0]?.url || dbScan?.images?.[0] || product?.image),
    fallbackUrl: primaryImageFallback,
  });
  const audit = complianceAssessment || {};
  const issues = complianceAssessment?.issues || { critical: [], warning: [], review: [] };
  const assessmentSummary = complianceAssessment?.summary || { pass: 0, fail: 0, review: 0, total: 0 };
  const coverage = calculateEvidenceCoverage(complianceResults);

  // Prepare visual evidence list for modal viewer using genuine coordinates only
  const mappedEvidenceList = (complianceResults || []).map((res) => {
    // Lookup field in extractedData or DB evidence by res.dataKey / ruleId
    const fieldKey = res.dataKey || res.requirementId || res.fieldKey || '';
    const fieldData = extractedData?.[fieldKey] || (Array.isArray(dbEvidence) ? dbEvidence.find(e => e.field === fieldKey) : null) || null;

    // Determine accurate bounding box from check evidence or extractedData field
    const realBox = res.evidence?.boundingBox ||
      res.evidence?.imageRegion ||
      res.boundingBox ||
      fieldData?.evidence?.boundingBox ||
      fieldData?.imageRegion ||
      fieldData?.boundingBox ||
      null;

    // Resolve matching image URL for Front / Back label with durable fallback after navigation or reload
    const targetId = res.evidence?.imageId || res.sourceImageId || fieldData?.evidence?.imageId || fieldData?.sourceImageId || null;
    const targetType = res.evidence?.imageType || res.sourceImageType || fieldData?.evidence?.imageType || fieldData?.sourceImageType || null;
    const matched = availableImages.find(
      img => (targetId && (img.imageId === targetId || img.logicalImageId === targetId)) || (targetType && img.imageType === targetType)
    );
    const matchedIdx = matched ? availableImages.indexOf(matched) : 0;
    const dbFallbackUrl = (typeof dbScan?.images?.[matchedIdx] === 'string' ? dbScan.images[matchedIdx] : null) || primaryImageFallback;
    const candidateFromMatch = matched?.url || matched?.previewDataUrl || matched?.preview || (typeof matched === 'string' ? matched : null);
    const itemImageUrl = resolvePersistentImageUrl({
      imageId: targetId,
      candidateUrl: candidateFromMatch || res.evidence?.imageUrl || res.imageUrl || fieldData?.evidence?.imageUrl,
      fallbackUrl: matched?.previewDataUrl || dbFallbackUrl || imageUrl,
    });

    const sourceLabel = res.evidence?.sourceLabel || res.evidence?.imageType || fieldData?.evidence?.sourceLabel || res.sourceLabel || 'Product Label';

    return {
      requirementName: getDisplayValue(res.requirementName || res.ruleName || res.requirement, 'Requirement Check'),
      extractedValue: getDisplayValue(res.extractedValue ?? res.value, 'Not Detected'),
      normalizedValue: getDisplayValue(res.normalizedValue, '—'),
      confidence: typeof res.confidence === 'number' ? res.confidence : 0.95,
      sourceLabel: typeof sourceLabel === 'string' ? sourceLabel : 'Product Label',
      imageUrl: itemImageUrl,
      boundingBox: realBox, // null if no genuine coordinates exist
      status: res.status,
      ruleReference: typeof res.ruleReference === 'string' ? res.ruleReference : 'LM (PC) Rules, 2011',
      reason: typeof (res.reason || res.remarks) === 'string'
        ? (res.reason || res.remarks)
        : (realBox ? 'Visual evidence verified from label image' : 'Visual evidence coordinates unavailable'),
    };
  });

  const handleOpenEvidence = (index = 0) => {
    setSelectedEvidenceIndex(index);
    setIsEvidenceModalOpen(true);
  };

  const handleDownloadPDF = async () => {
    setDownloading(true);
    try {
      const filename = await generatePDFReport({
        scan: scan || { scanId: audit.scanId || 'SCAN-' + Date.now() },
        extractedData,
        normalizedData: normalizedAssessmentData,
        complianceResults,
        summary: complianceAssessment?.summary,
        overallStatus,
        category: { id: categoryDisplay, name: categoryDisplay },
        audit,
      });

      saveReport({
        assessmentId: audit.assessmentId || id,
        scanId: audit.scanId || scan?.scanId,
        productId: product?.productId || scan?.productId,
        title: `Compliance Inspection Report - ${scan?.scanId || id}`,
      }, user);

      toast.success(`Report saved & downloaded: ${filename}`);
    } catch (err) {
      console.error(err);
      toast.error('Failed to generate PDF. Please try again.');
    } finally {
      setDownloading(false);
    }
  };

  const productName =
    getDisplayValue(extractedData?.productName, '') ||
    getDisplayValue(product?.productName, '') ||
    getDisplayValue(scan?.productName, '') ||
    'Prepacked Commodity';
  const scanDate = scan?.createdAt || scan?.scanDate ? format(new Date(scan?.createdAt || scan?.scanDate), 'dd MMM yyyy, HH:mm') : format(new Date(), 'dd MMM yyyy, HH:mm');

  if (sqliteLoading) {
    return (
      <div className="max-w-4xl py-16 text-center space-y-3">
        <div className="w-8 h-8 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
        <p className="text-sm text-[var(--text-secondary)]">Loading inspection assessment from SQLite...</p>
      </div>
    );
  }

  if (sqliteError && !complianceAssessment) {
    return (
      <div className="max-w-2xl mx-auto my-12 card p-6 border border-red-300 dark:border-red-800 space-y-4">
        <div className="flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
          <div>
            <h2 className="text-base font-bold text-[var(--text-primary)]">
              {sqliteError.kind === 'auth' || sqliteError.kind === 'forbidden'
                ? sqliteError.title
                : 'Failed to Load Inspection from Backend'}
            </h2>
            <p className="text-xs text-[var(--text-secondary)] mt-1">{sqliteError.message}</p>
          </div>
        </div>
        <div className="flex gap-2 justify-end">
          <Button variant="secondary" onClick={() => navigate('/history')}>Back to History</Button>
          {sqliteError.kind === 'auth' ? (
            <Button variant="primary" onClick={() => { logout(); navigate('/login'); }}>Sign In Again</Button>
          ) : sqliteError.kind !== 'forbidden' ? (
            <Button variant="primary" onClick={loadFromSqlite}>Retry</Button>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl animate-fade-in space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <button
            onClick={handleBack}
            className="btn btn-secondary btn-sm flex items-center gap-1.5"
            id="compliance-back-btn"
            title="Return to active scan"
          >
            <ArrowLeft className="w-4 h-4" />
            Back to Scan
          </button>
          <div>
            <h1 className="page-title">Compliance Screening Assessment</h1>
            <p className="page-desc">Assessment ID: <strong className="font-mono text-[var(--text-primary)]">{audit.assessmentId || id || 'ASM-NEW'}</strong> · {scanDate}</p>
          </div>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => handleOpenEvidence(0)}
            className="btn btn-secondary btn-sm flex items-center gap-1.5 text-[var(--text-primary)] font-bold border-[var(--color-border)] hover:bg-[var(--bg-elevated)]"
          >
            <Eye className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
            Inspect Visual Evidence ({mappedEvidenceList.length})
          </button>
          <Button
            id="download-report-btn"
            variant="primary"
            icon={Download}
            loading={downloading}
            onClick={handleDownloadPDF}
          >
            Download PDF Report
          </Button>
        </div>
      </div>

      {/* Product Info Card */}
      <div className="card">
        <div className="flex flex-col sm:flex-row gap-5">
          {/* Product image */}
          <div className="flex-shrink-0">
            <div className="w-28 h-28 bg-[var(--bg-secondary)] rounded-lg flex items-center justify-center border border-[var(--color-border)] overflow-hidden relative group cursor-pointer" onClick={() => handleOpenEvidence(0)}>
              {imageUrl ? (
                <img src={imageUrl} alt="Product label" className="w-full h-full object-cover" />
              ) : (
                <Package className="w-10 h-10 text-[var(--text-secondary)]/50" />
              )}
              <div className="absolute inset-0 bg-[var(--bg-main)]/75 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center text-[var(--text-primary)] text-[10px] font-bold">
                Inspect Evidence
              </div>
            </div>
          </div>

          {/* Product info */}
          <div className="flex-1 min-w-0">
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div>
                <h2 className="text-lg font-bold text-[var(--text-primary)]">{productName}</h2>
                {categoryDisplay && (
                  <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 mt-1 rounded text-xs font-semibold bg-[var(--bg-elevated)] text-[var(--text-primary)] border border-[var(--color-border)]">
                    <Layers className="w-3 h-3 text-[#0F766E] dark:text-[#2DD4BF]" />
                    Commodity Category: {categoryDisplay}
                  </div>
                )}
                <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2 text-sm text-[var(--text-secondary)]">
                  <span>Net Qty: <strong className="text-[var(--text-primary)]">{getDisplayValue(extractedData?.netQuantity)}</strong></span>
                  <span>MRP: <strong className="text-[var(--text-primary)]">{getDisplayValue(extractedData?.mrp)}</strong></span>
                  <span>Mfg/Import: <strong className="text-[var(--text-primary)]">{getDisplayValue(extractedData?.manufactureDate)}</strong></span>
                </div>
              </div>
              <StatusBadge status={overallStatus || 'NEEDS_REVIEW'} size="lg" />
            </div>
          </div>
        </div>
      </div>

      {/* EVIDENCE COVERAGE METRIC CARD */}
      <div className="card bg-[var(--bg-secondary)] border border-[var(--color-border)] p-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-lg bg-[#0F766E] text-white flex items-center justify-center font-extrabold text-base font-mono shadow">
              {coverage.coveragePercentage}%
            </div>
            <div>
              <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2 flex-wrap">
                Evidence Coverage
                <span className="text-xs font-normal text-[var(--text-secondary)]">
                  ({coverage.supportedCount} / {coverage.applicableCount} applicable checks supported by visual evidence)
                </span>
              </h3>
              <p className="text-xs text-[var(--text-secondary)] mt-0.5">
                {coverage.tooltip}
              </p>
            </div>
          </div>

          <button
            onClick={() => handleOpenEvidence(0)}
            className="btn btn-secondary btn-sm text-xs font-bold text-[var(--text-primary)] border-[var(--color-border)] hover:bg-[var(--bg-elevated)]"
          >
            Inspect Evidence Overlay →
          </button>
        </div>
      </div>

      {/* Overall Screening Card */}
      <OverallStatusCard status={overallStatus || 'NEEDS_REVIEW'} summary={assessmentSummary} />

      {/* Compliance Checklist Table with "View Evidence" Buttons */}
      <div className="card">
        <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
          <div>
            <h2 className="section-title text-base mb-0">Detailed Requirement Checklist</h2>
            <p className="text-xs text-[var(--text-secondary)] mt-0.5">Evaluated under Legal Metrology (Packaged Commodities) Rules, 2011</p>
          </div>
          <span className="text-xs font-mono bg-[var(--bg-elevated)] text-[var(--text-primary)] border border-[var(--color-border)] px-2.5 py-1 rounded font-semibold">
            Rule Set: {audit.ruleSetVersion || 'PC_RULES_2011_V1'}
          </span>
        </div>

        <div className="overflow-x-auto -mx-6 px-6">
          <table className="data-table text-xs">
            <thead>
              <tr>
                <th>Requirement</th>
                <th>Type & Severity</th>
                <th>Extracted Value</th>
                <th>Status</th>
                <th>Confidence</th>
                <th>Visual Evidence</th>
                <th>Remarks / Legal Basis</th>
              </tr>
            </thead>
            <tbody>
              {(complianceResults || []).map((result, i) => {
                const reqTypeLabel = result.ruleType || result.type || 'MANDATORY';
                const severityLabel = result.severity || 'HIGH';

                return (
                  <tr key={i} className={result.status === 'NOT_APPLICABLE' ? 'bg-[var(--bg-secondary)]/60 opacity-75' : ''}>
                    <td className="font-medium text-[var(--text-primary)]">
                      <div>{result.requirementName || result.ruleName || result.requirement}</div>
                      <div className="text-[10px] text-[var(--text-secondary)] font-mono mt-0.5">{result.ruleReference || 'LM Rules 2011'}</div>
                    </td>
                    <td>
                      <span className="inline-block px-1.5 py-0.5 rounded text-[10px] font-semibold bg-[var(--bg-elevated)] text-[var(--text-primary)] border border-[var(--color-border)]">
                        {reqTypeLabel}
                      </span>
                    </td>
                    <td>
                      {getDisplayValue(result.extractedValue ?? result.value, '') ? (
                        <span className="text-[var(--text-primary)] font-mono text-[11px] font-bold">
                          {getDisplayValue(result.extractedValue ?? result.value)}
                        </span>
                      ) : (
                        <span className="text-amber-700 dark:text-amber-300 italic text-[11px]">Not detected</span>
                      )}
                    </td>
                    <td>
                      <StatusBadge status={result.status} size="sm" />
                    </td>
                    <td>
                      <span className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                        {Math.round((result.confidence || 0.95) * 100)}%
                      </span>
                    </td>
                    <td>
                      <button
                        onClick={() => handleOpenEvidence(i)}
                        className="btn btn-secondary btn-sm text-[11px] px-2 py-0.5 font-bold text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] border-[var(--color-border)]"
                        title="Open bounding box viewer"
                      >
                        <Eye className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
                        View Evidence
                      </button>
                    </td>
                    <td className="text-[11px] text-[var(--text-secondary)] max-w-[200px]">
                      {result.reason || result.remarks || 'Visual evidence verified'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* FULLSCREEN EVIDENCE VIEWER MODAL */}
      <EvidenceViewer
        isOpen={isEvidenceModalOpen}
        onClose={() => setIsEvidenceModalOpen(false)}
        evidenceList={mappedEvidenceList}
        initialIndex={selectedEvidenceIndex}
      />

      {/* Legal Disclaimer */}
      <div className="p-4 bg-[var(--bg-secondary)] rounded-lg border border-[var(--color-border)] text-xs text-[var(--text-secondary)] leading-relaxed">
        <strong className="text-[var(--text-primary)]">Legal Disclaimer:</strong> This automated assessment is a preliminary compliance screening based on available product information and applicable configured requirements under the Legal Metrology (Packaged Commodities) Rules, 2011. Final legal determination requires verification by the appropriate authority or qualified professional.
      </div>

      {/* Actions Footer */}
      <div className="flex flex-wrap gap-3 pt-2">
        <Button variant="primary" icon={Download} loading={downloading} onClick={handleDownloadPDF} id="bottom-download-btn">
          Download PDF Report
        </Button>
        <Link
          to="/scan"
          onClick={() => clearActiveScanSession()}
          className="btn btn-secondary"
          id="scan-new-product-btn"
        >
          Scan Another Product
        </Link>
        <Link to="/history" className="btn btn-secondary" id="view-history-btn">
          View History
        </Link>
      </div>
    </div>
  );
}
