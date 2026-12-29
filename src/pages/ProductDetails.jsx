// ============================================================
// NetQ Check — Product Details & Inspection Timeline Page
// Master product details, inspection timeline & inspection comparison modal
// ============================================================

import { useState, useEffect, useCallback } from 'react';
import { useParams, Link } from 'react-router-dom';
import { StatusBadge } from '../components/ui/StatusBadge';
import BackendErrorBanner from '../components/ui/BackendErrorBanner';
import ScanComparisonModal from '../components/comparison/ScanComparisonModal';
import {
  classifyBackendError,
  fetchProductDetailFromSQLite,
} from '../services/compliance/pythonComplianceService';
import { ArrowLeft, Package, Calendar, Factory, History, FileText, ChevronRight, PlusCircle, ArrowRightLeft } from 'lucide-react';
import { format } from 'date-fns';
import toast from 'react-hot-toast';

export default function ProductDetails() {
  const { id } = useParams();
  const [isCompareOpen, setIsCompareOpen] = useState(false);
  const [product, setProduct] = useState(null);
  const [scans, setScans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState(null);

  const loadProductDetail = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const detail = await fetchProductDetailFromSQLite(id);
      setProduct(detail.product || null);
      setScans(detail.scans || []);
    } catch (err) {
      if (err?.status === 404) {
        setProduct(null);
        setScans([]);
      } else {
        setBackendError(classifyBackendError(err));
      }
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    loadProductDetail();
  }, [loadProductDetail]);

  if (loading) {
    return (
      <div className="max-w-4xl py-16 text-center space-y-3">
        <div className="w-8 h-8 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
        <p className="text-sm text-[var(--text-secondary)]">Loading product inventory details from SQLite...</p>
      </div>
    );
  }

  if (backendError) {
    return (
      <div className="max-w-3xl py-8 space-y-4">
        <BackendErrorBanner error={backendError} onRetry={loadProductDetail} />
        <div>
          <Link to="/products" className="btn btn-secondary btn-sm inline-flex items-center gap-1.5">
            <ArrowLeft className="w-4 h-4" />
            Back to Products Catalog
          </Link>
        </div>
      </div>
    );
  }

  if (!product) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="text-center p-8">
          <Package className="w-12 h-12 text-[var(--text-secondary)]/50 mx-auto mb-3" />
          <h3 className="text-lg font-bold text-[var(--text-primary)]">Product Not Found</h3>
          <p className="text-[var(--text-secondary)] text-sm mt-1 mb-4">No master product entry was found with ID: {id}</p>
          <Link to="/products" className="btn btn-primary">
            Back to Products Catalog
          </Link>
        </div>
      </div>
    );
  }

  const currentScan = scans[0] || null;
  const previousScan = scans.length > 1 ? scans[1] : scans[0];

  const handleOpenCompare = () => {
    if (scans.length < 1) {
      toast.error('Insufficient scans to compare');
      return;
    }
    setIsCompareOpen(true);
  };

  return (
    <div className="max-w-4xl space-y-6 animate-fade-in">
      {/* Top Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <Link to="/products" className="btn btn-secondary btn-sm">
            <ArrowLeft className="w-4 h-4" />
            Products
          </Link>
          <div>
            <h1 className="page-title">{product.productName}</h1>
            <p className="page-desc">Product Master ID: <span className="font-mono font-semibold text-[var(--text-primary)]">{product.productId}</span></p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {scans.length >= 1 && (
            <button
              onClick={handleOpenCompare}
              disabled={scans.length < 2}
              title={scans.length < 2 ? 'At least 2 inspections are needed to compare revisions' : 'Compare two inspections'}
              className="btn btn-secondary btn-sm flex items-center gap-1.5 font-semibold text-[var(--text-primary)] border-[var(--color-border)] hover:bg-[var(--bg-elevated)] disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ArrowRightLeft className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
              Compare Inspections ({scans.length})
            </button>
          )}

          <Link to="/scan" className="btn btn-primary btn-sm flex items-center gap-1.5">
            <PlusCircle className="w-4 h-4" />
            New Inspection Scan
          </Link>
        </div>
      </div>

      {/* Product Overview Card */}
      <div className="card">
        <div className="flex flex-col md:flex-row gap-6 items-start">
          <div className="w-32 h-32 bg-[var(--bg-secondary)] rounded-lg flex items-center justify-center border border-[var(--color-border)] overflow-hidden flex-shrink-0">
            {product.image && !product.image.startsWith('blob:') ? (
              <img
                src={product.image}
                alt={product.productName}
                className="w-full h-full object-cover"
                onError={(e) => {
                  e.currentTarget.style.display = 'none';
                  if (e.currentTarget.parentElement) {
                    e.currentTarget.parentElement.innerHTML = '<svg class="w-12 h-12 text-[var(--text-secondary)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg>';
                  }
                }}
              />
            ) : (
              <Package className="w-12 h-12 text-[var(--text-secondary)]" />
            )}
          </div>

          <div className="flex-1 space-y-3">
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div>
                <span className="text-xs font-semibold text-[var(--text-primary)] bg-[var(--bg-elevated)] px-2.5 py-0.5 rounded border border-[var(--color-border)] uppercase tracking-wide">
                  {product.categoryId}
                </span>
                <h2 className="text-xl font-bold text-[var(--text-primary)] mt-1">{product.productName}</h2>
                <p className="text-xs text-[var(--text-secondary)]">{product.genericName}</p>
              </div>
              <StatusBadge status={product.latestStatus || 'COMPLIANT'} size="lg" />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-3 border-t border-[var(--color-border)] text-xs">
              <div className="flex items-center gap-2 text-[var(--text-secondary)]">
                <Factory className="w-4 h-4 text-[var(--text-secondary)]" />
                <div>
                  <div className="text-[10px] text-[var(--text-secondary)] uppercase font-bold">Manufacturer</div>
                  <div className="font-semibold text-[var(--text-primary)]">{product.manufacturer || 'N/A'}</div>
                </div>
              </div>

              <div className="flex items-center gap-2 text-[var(--text-secondary)]">
                <Calendar className="w-4 h-4 text-[var(--text-secondary)]" />
                <div>
                  <div className="text-[10px] text-[var(--text-secondary)] uppercase font-bold">Last Scanned Date</div>
                  <div className="font-semibold text-[var(--text-primary)]">
                    {product.lastScannedAt ? format(new Date(product.lastScannedAt), 'dd MMM yyyy, HH:mm') : 'Never'}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 text-[var(--text-secondary)]">
                <History className="w-4 h-4 text-[var(--text-secondary)]" />
                <div>
                  <div className="text-[10px] text-[var(--text-secondary)] uppercase font-bold">Total Inspections</div>
                  <div className="font-bold text-[var(--text-primary)] text-sm">{scans.length || product.totalScans || 0} Scans</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Inspection History Timeline */}
      <div className="card">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h2 className="section-title text-base mb-0">Inspection Timeline</h2>
            <p className="text-xs text-[var(--text-secondary)]">Historical compliance assessments recorded for this commodity</p>
          </div>
          <span className="text-xs font-semibold bg-[var(--bg-elevated)] border border-[var(--color-border)] px-3 py-1 rounded text-[var(--text-primary)]">
            {scans.length} Record(s)
          </span>
        </div>

        {scans.length === 0 ? (
          <div className="text-center py-10 border-2 border-dashed border-[var(--color-border)] rounded-lg">
            <History className="w-10 h-10 text-[var(--text-secondary)]/50 mx-auto mb-2" />
            <h4 className="text-sm font-semibold text-[var(--text-primary)]">No Historical Scans</h4>
            <p className="text-xs text-[var(--text-secondary)] mt-1">This product catalog entry has no recorded inspection scans yet.</p>
          </div>
        ) : (
          <div className="relative pl-6 space-y-6 before:absolute before:left-2.5 before:top-2 before:bottom-2 before:w-0.5 before:bg-[var(--color-border)]">
            {scans.map((scan, idx) => {
              const status = scan.status || 'NEEDS_REVIEW';

              return (
                <div key={scan.scanId} className="relative group">
                  {/* Timeline dot */}
                  <div className={`absolute -left-[1.625rem] top-1.5 w-3.5 h-3.5 rounded-full border-2 border-[var(--bg-card)] ring-2 ${
                    status === 'COMPLIANT' ? 'bg-emerald-600 ring-[#4E9464]/30' :
                    status === 'NON_COMPLIANT' ? 'bg-[#C84B4E] ring-[#C84B4E]/30' : 'bg-[#C99038] ring-[#C99038]/30'
                  }`} />

                  <div className="p-4 bg-[var(--bg-secondary)] hover:bg-[var(--bg-elevated)] rounded-lg border border-[var(--color-border)] transition-colors flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-bold text-[var(--text-primary)] text-sm">
                          Scan #{String(scans.length - idx).padStart(3, '0')}
                        </span>
                        <span className="font-mono text-xs text-[var(--text-secondary)]">
                          [{scan.scanId}]
                        </span>
                        <StatusBadge status={status} size="sm" />
                      </div>

                      <div className="text-xs text-[var(--text-secondary)] flex items-center gap-3 flex-wrap">
                        <span>Inspector: <strong className="text-[var(--text-primary)]">{scan.userName || 'Not recorded'}</strong></span>
                        <span>Date: <strong className="text-[var(--text-primary)]">{format(new Date(scan.createdAt), 'dd MMM yyyy, HH:mm')}</strong></span>
                        <span>Ruleset: <code className="text-[var(--text-primary)] bg-[var(--bg-elevated)] px-1.5 py-0.5 rounded">{scan.ruleSetVersion || 'PC_RULES_2011_V1'}</code></span>
                      </div>
                    </div>

                    <Link
                      to={`/result/${scan.assessmentId || scan.scanId}`}
                      className="btn btn-secondary btn-sm flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] border-[var(--color-border)]"
                    >
                      <FileText className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
                      View Assessment
                      <ChevronRight className="w-3.5 h-3.5" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* SCAN COMPARISON MODAL */}
      <ScanComparisonModal
        isOpen={isCompareOpen}
        onClose={() => setIsCompareOpen(false)}
        currentScan={currentScan}
        previousScan={previousScan}
      />
    </div>
  );
}
