// ============================================================
// NetQ Check — Inspection Reports Center
// Access, regenerate and download compliance reports connected to scan assessments
// ============================================================

import { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { Download, Eye, FileText, CheckCircle, XCircle, AlertTriangle, Search } from 'lucide-react';
import { StatusBadge } from '../components/ui/StatusBadge';
import Button from '../components/ui/Button';
import { EditableExportButtons } from '../components/inspection/InspectionReviewPanel';
import BackendErrorBanner from '../components/ui/BackendErrorBanner';
import {
  classifyBackendError,
  fetchInspectionDetailFromSQLite,
  fetchReportsFromSQLite,
  recordReportInSQLite,
} from '../services/compliance/pythonComplianceService';
import { generatePDFReport } from '../services/reportService';
import { format } from 'date-fns';
import toast from 'react-hot-toast';

export default function Reports() {
  const [downloadingId, setDownloadingId] = useState(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [inspections, setInspections] = useState([]);
  const [generatedCount, setGeneratedCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState(null);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const data = await fetchReportsFromSQLite({ search: searchTerm });
      setInspections(data.inspections || []);
      setGeneratedCount(Number(data.generatedCount || 0));
    } catch (err) {
      setBackendError(classifyBackendError(err));
    } finally {
      setLoading(false);
    }
  }, [searchTerm]);

  useEffect(() => {
    loadReports();
  }, [loadReports]);

  const handleDownload = async (scanItem) => {
    setDownloadingId(scanItem.scanId);
    try {
      const detail = await fetchInspectionDetailFromSQLite(scanItem.assessmentId || scanItem.scanId);
      const assessment = detail.assessment;
      const product = detail.product;
      const extractedData = detail.declarations || detail.scan?.normalizedData || {};
      const complianceResults = assessment?.checks || [];
      const summary = assessment?.summary || {
        total: complianceResults.length,
        passedCount: complianceResults.filter(r => r.status === 'PASS').length,
        failedCount: complianceResults.filter(r => r.status === 'FAIL').length,
        reviewCount: complianceResults.filter(r => r.status === 'REVIEW' || r.status === 'NEEDS_REVIEW').length,
      };

      const filename = await generatePDFReport({
        scan: detail.scan || scanItem,
        extractedData,
        normalizedData: detail.scan?.normalizedData || extractedData,
        complianceResults,
        summary,
        overallStatus: assessment?.overallStatus || scanItem.overallStatus,
        category: { id: scanItem.category, name: scanItem.category },
        audit: assessment,
        images: detail.images || [],
      });

      await recordReportInSQLite({
        assessmentId: assessment?.assessmentId || scanItem.assessmentId,
        scanId: scanItem.scanId,
        productId: product?.productId || scanItem.productId,
        title: `Compliance Inspection Report - ${scanItem.scanId}`,
      });

      setGeneratedCount((prev) => prev + 1);
      toast.success(`Report saved & downloaded: ${filename}`);
    } catch (err) {
      console.error(err);
      toast.error(err?.message || 'PDF generation failed. Please try again.');
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="animate-fade-in space-y-6">
      <div className="page-header">
        <div>
          <h1 className="page-title">Inspection Reports Center</h1>
          <p className="page-desc">
            Download and view Legal Metrology preliminary screening reports ({inspections.length} Ready · {generatedCount} Report Export{generatedCount === 1 ? '' : 's'} Recorded)
          </p>
        </div>
        <Link to="/scan" className="btn btn-primary">
          Scan & Generate Report
        </Link>
      </div>

      {/* Search Bar */}
      <div className="card p-4">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search report by scan ID, product name or category..."
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
            className="form-input pl-9 text-xs"
          />
        </div>
      </div>

      {/* Reports List */}
      {backendError ? (
        <BackendErrorBanner error={backendError} onRetry={loadReports} />
      ) : loading ? (
        <div className="card py-12 text-center space-y-2.5">
          <div className="w-7 h-7 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-xs text-[var(--text-secondary)]">Loading compliance reports from SQLite...</p>
        </div>
      ) : inspections.length === 0 ? (
        <div className="card text-center py-12">
          <FileText className="w-12 h-12 text-[var(--text-secondary)]/50 mx-auto mb-3" />
          <h3 className="font-semibold text-[var(--text-primary)] text-base">No Reports Found</h3>
          <p className="text-[var(--text-secondary)] text-xs mt-1">
            {searchTerm ? 'No inspection reports match your search criteria.' : 'No completed inspections found in SQLite yet.'}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4">
          {inspections.map((scan) => {
            const productName = scan.productName || 'Prepacked Commodity';
            const status = scan.overallStatus || scan.scanStatus;

            return (
              <div key={scan.scanId} className="card card-hover">
                <div className="flex flex-col sm:flex-row gap-4 items-start sm:items-center">
                  <div className="w-12 h-12 bg-[var(--bg-elevated)] text-[#0F766E] dark:text-[#2DD4BF] border border-[var(--color-border)] rounded-lg flex items-center justify-center flex-shrink-0">
                    <FileText className="w-6 h-6" />
                  </div>

                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="font-bold text-[var(--text-primary)]">{productName}</h3>
                      <StatusBadge status={status} size="sm" />
                    </div>

                    <div className="flex flex-wrap gap-x-4 gap-y-1 mt-1 text-xs text-[var(--text-secondary)] font-mono">
                      <span>Inspection ID: <strong className="text-[var(--text-primary)]">{scan.scanId}</strong></span>
                      <span>Date: {format(new Date(scan.createdAt), 'dd MMM yyyy, HH:mm')}</span>
                      <span>Category: {scan.category}</span>
                    </div>

                    {scan.summary && (() => {
                      const passedCount = scan.summary.passedCount ?? scan.summary.pass ?? 0;
                      const failedCount = scan.summary.failedCount ?? scan.summary.fail ?? 0;
                      const reviewCount = scan.summary.reviewCount ?? scan.summary.review ?? 0;
                      return (
                        <div className="flex gap-3 mt-2 text-xs">
                          <span className="text-emerald-700 dark:text-emerald-300 font-semibold flex items-center gap-1">
                            <CheckCircle className="w-3.5 h-3.5" /> {passedCount} Passed
                          </span>
                          {failedCount > 0 && (
                            <span className="text-red-700 dark:text-red-300 font-semibold flex items-center gap-1">
                              <XCircle className="w-3.5 h-3.5" /> {failedCount} Failed
                            </span>
                          )}
                          {reviewCount > 0 && (
                            <span className="text-amber-700 dark:text-amber-300 font-semibold flex items-center gap-1">
                              <AlertTriangle className="w-3.5 h-3.5" /> {reviewCount} Review
                            </span>
                          )}
                        </div>
                      );
                    })()}
                  </div>

                  <div className="flex gap-2 flex-shrink-0 flex-wrap">
                    <Link
                      to={`/result/${scan.assessmentId || scan.scanId}`}
                      className="btn btn-secondary btn-sm text-xs font-semibold text-[var(--text-primary)]"
                    >
                      <Eye className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
                      View
                    </Link>
                    <Button
                      variant="primary"
                      size="sm"
                      icon={Download}
                      loading={downloadingId === scan.scanId}
                      onClick={() => handleDownload(scan)}
                    >
                      Download PDF
                    </Button>
                    <EditableExportButtons targetId={scan.assessmentId || scan.scanId} onComplete={loadReports}/>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
