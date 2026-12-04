// ============================================================
// NetQ Check — Inspection History Page
// Real database query for scan history with multi-parameter search & filtering
// ============================================================

import React, { useState, useEffect, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Search, Filter, Eye, Download, History, PlusCircle, ArrowUpDown, Calendar, UserCheck, AlertCircle, RefreshCw, Database, LogIn, ShieldAlert } from 'lucide-react';
import { StatusBadge } from '../components/ui/StatusBadge';
import Button from '../components/ui/Button';
import { searchScans } from '../services/repositories/scanRepository';
import { getAssessmentByScanId, getAssessmentById } from '../services/repositories/assessmentRepository';
import { getProductById } from '../services/repositories/productRepository';
import { PRODUCT_CATEGORIES } from '../services/ruleEngine/productCategories';
import { generatePDFReport } from '../services/reportService';
import { saveReport } from '../services/repositories/reportRepository';
import {
  classifyBackendError,
  fetchInspectionsFromSQLite,
  fetchInspectionDetailFromSQLite,
  migrateLegacyScansToSQLite,
} from '../services/compliance/pythonComplianceService';
import { useAuth } from '../contexts/AuthContext';
import { format } from 'date-fns';
import toast from 'react-hot-toast';

export default function ScanHistory() {
  const [activeStatus, setActiveStatus] = useState('ALL');
  const [activeCategory, setActiveCategory] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [sortOrder, setSortOrder] = useState('NEWEST'); // NEWEST | OLDEST
  const [downloadingId, setDownloadingId] = useState(null);
  const [inspections, setInspections] = useState([]);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState(null);
  const [migrating, setMigrating] = useState(false);

  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const loadInspections = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const items = await fetchInspectionsFromSQLite({
        search: searchQuery,
        category: activeCategory,
        status: activeStatus,
      });
      setInspections(items);
    } catch (err) {
      setBackendError(classifyBackendError(err));
    } finally {
      setLoading(false);
    }
  }, [searchQuery, activeCategory, activeStatus]);

  useEffect(() => {
    loadInspections();
  }, [loadInspections]);

  const legacyScansCount = (() => {
    try {
      const raw = searchScans({});
      return Array.isArray(raw) ? raw.length : 0;
    } catch {
      return 0;
    }
  })();

  const handleMigrateLegacy = async () => {
    setMigrating(true);
    try {
      const legacyScans = searchScans({});
      const legacyProducts = [];
      const legacyAssessments = [];
      const seenProd = new Set();

      legacyScans.forEach((s) => {
        if (s.productId && !seenProd.has(s.productId)) {
          seenProd.add(s.productId);
          const p = getProductById(s.productId);
          if (p) legacyProducts.push(p);
        }
        const a = getAssessmentByScanId(s.scanId) || getAssessmentById(s.assessmentId);
        if (a) legacyAssessments.push(a);
      });

      const res = await migrateLegacyScansToSQLite({
        products: legacyProducts,
        scans: legacyScans,
        assessments: legacyAssessments,
        actor: { userName: user?.displayName || user?.name || 'Officer', userRole: user?.role || 'INSPECTOR' },
      });
      toast.success(`Migrated ${res.migratedScans} scan(s) to SQLite (${res.skippedScans} skipped).`);
      await loadInspections();
    } catch (err) {
      toast.error(err?.message || 'Legacy migration failed.');
    } finally {
      setMigrating(false);
    }
  };

  const sortedScans = [...inspections].sort((a, b) => {
    const timeA = new Date(a.createdAt).getTime();
    const timeB = new Date(b.createdAt).getTime();
    return sortOrder === 'NEWEST' ? timeB - timeA : timeA - timeB;
  });

  const handleDownload = async (scan) => {
    setDownloadingId(scan.scanId);
    try {
      const detail = await fetchInspectionDetailFromSQLite(scan.assessmentId || scan.scanId);
      const assessment = detail.assessment;
      const product = detail.product;
      const extractedData = detail.declarations || detail.scan?.normalizedData || {};
      const complianceResults = assessment?.checks || [];
      const summary = assessment?.summary || {
        total: complianceResults.length,
        pass: complianceResults.filter(r => r.status === 'PASS').length,
        fail: complianceResults.filter(r => r.status === 'FAIL').length,
        review: complianceResults.filter(r => r.status === 'NEEDS_REVIEW').length,
      };

      const filename = await generatePDFReport({
        scan: detail.scan || scan,
        extractedData,
        complianceResults,
        summary,
        overallStatus: assessment?.overallStatus || scan.overallStatus,
        audit: assessment,
      });

      saveReport({
        assessmentId: assessment?.assessmentId || scan.assessmentId,
        scanId: scan.scanId,
        productId: product?.productId || scan.productId,
        title: `Inspection Report - ${scan.scanId}`,
      }, user);

      toast.success(`Report saved & downloaded: ${filename}`);
    } catch (err) {
      console.error(err);
      toast.error(err?.message || 'Failed to generate report');
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="animate-fade-in space-y-6">
      {/* Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Inspection History</h1>
          <p className="page-desc">{sortedScans.length} total inspections recorded in platform</p>
        </div>
        <div className="flex items-center gap-2">
          {legacyScansCount > 0 && (user?.role === 'ADMIN' || user?.role === 'SUPERVISOR') && (
            <button
              onClick={handleMigrateLegacy}
              disabled={migrating}
              className="btn btn-secondary flex items-center gap-1.5 text-xs"
              id="migrate-legacy-btn"
            >
              <Database className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
              {migrating ? 'Migrating...' : `Migrate Legacy (${legacyScansCount})`}
            </button>
          )}
          <Link to="/scan" className="btn btn-primary flex items-center gap-1.5 shadow-sm">
            <PlusCircle className="w-4 h-4" />
            New Inspection Scan
          </Link>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="card p-4 space-y-3">
        <div className="flex flex-col md:flex-row gap-3 items-stretch md:items-center justify-between">
          {/* Search Box */}
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              id="history-search"
              type="text"
              className="form-input pl-9 text-xs"
              placeholder="Search by Inspection ID, Product Name, Brand, Inspector..."
              value={searchQuery}
              onChange={e => setSearchQuery(e.target.value)}
            />
          </div>

          {/* Controls */}
          <div className="flex items-center gap-2 flex-wrap">
            {/* Category Filter */}
            <select
              value={activeCategory}
              onChange={e => setActiveCategory(e.target.value)}
              className="form-input text-xs font-medium text-[var(--text-primary)] py-1.5"
            >
              <option value="ALL">All Categories</option>
              {PRODUCT_CATEGORIES.map(c => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>

            {/* Status Filter */}
            <select
              value={activeStatus}
              onChange={e => setActiveStatus(e.target.value)}
              className="form-input text-xs font-medium text-[var(--text-primary)] py-1.5"
            >
              <option value="ALL">All Statuses</option>
              <option value="COMPLIANT">Compliant</option>
              <option value="NON_COMPLIANT">Non-Compliant</option>
              <option value="NEEDS_REVIEW">Needs Review</option>
            </select>

            {/* Sort Toggle */}
            <button
              onClick={() => setSortOrder(prev => prev === 'NEWEST' ? 'OLDEST' : 'NEWEST')}
              className="btn btn-secondary btn-sm flex items-center gap-1.5 text-xs font-semibold"
            >
              <ArrowUpDown className="w-3.5 h-3.5" />
              {sortOrder === 'NEWEST' ? 'Newest First' : 'Oldest First'}
            </button>
          </div>
        </div>
      </div>

      {/* History Table */}
      <div className="card">
        {loading ? (
          <div className="text-center py-12 space-y-2">
            <div className="w-7 h-7 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
            <p className="text-xs text-[var(--text-secondary)]">Loading SQLite inspection records...</p>
          </div>
        ) : backendError ? (
          <div className="p-4 rounded-lg border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/40 flex items-center justify-between gap-3">
            <div className="flex items-start gap-2.5 text-xs text-red-800 dark:text-red-200">
              {backendError.kind === 'forbidden' ? (
                <ShieldAlert className="w-4 h-4 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
              ) : (
                <AlertCircle className="w-4 h-4 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
              )}
              <div>
                <p className="font-semibold">
                  {backendError.kind === 'auth' || backendError.kind === 'forbidden'
                    ? backendError.title
                    : 'SQLite Backend Unavailable'}
                </p>
                <p className="mt-0.5">{backendError.message}</p>
              </div>
            </div>
            {backendError.kind === 'auth' ? (
              <button
                onClick={() => {
                  logout();
                  navigate('/login');
                }}
                className="btn btn-primary btn-sm flex items-center gap-1 text-xs whitespace-nowrap"
              >
                <LogIn className="w-3.5 h-3.5" />
                Sign In Again
              </button>
            ) : backendError.kind === 'forbidden' ? (
              <Link to="/dashboard" className="btn btn-secondary btn-sm text-xs whitespace-nowrap">
                Dashboard
              </Link>
            ) : (
              <button onClick={loadInspections} className="btn btn-secondary btn-sm flex items-center gap-1 text-xs whitespace-nowrap">
                <RefreshCw className="w-3.5 h-3.5" />
                Retry
              </button>
            )}
          </div>
        ) : sortedScans.length === 0 ? (
          <div className="text-center py-12">
            <History className="w-10 h-10 text-[var(--text-secondary)]/50 mx-auto mb-3" />
            <h3 className="font-semibold text-[var(--text-primary)] text-base">No Inspection Records</h3>
            <p className="text-[var(--text-secondary)] text-xs mt-1">No inspections matched your filter criteria or SQLite database is empty.</p>
          </div>
        ) : (
          <div className="overflow-x-auto -mx-6 px-6">
            <table className="data-table text-xs">
              <thead>
                <tr>
                  <th>Inspection ID</th>
                  <th>Product</th>
                  <th>Category</th>
                  <th>Inspector</th>
                  <th>Date</th>
                  <th>Status</th>
                  <th>Issues / Summary</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {sortedScans.map(scan => {
                  const productName = scan.productName || 'Prepacked Commodity';
                  const status = scan.overallStatus || scan.scanStatus || 'NEEDS_REVIEW';
                  const summary = scan.summary || {};
                  const failedCount = summary.failedCount ?? summary.fail ?? 0;
                  const reviewCount = summary.reviewCount ?? summary.review ?? 0;

                  return (
                    <tr key={scan.scanId} className="hover:bg-[var(--bg-elevated)]/60">
                      <td className="font-mono text-[var(--text-primary)] font-bold">{scan.scanId}</td>
                      <td>
                        <div className="font-bold text-[var(--text-primary)] line-clamp-1">{productName}</div>
                        {scan.productId && (
                          <Link to={`/products/${scan.productId}`} className="text-[10px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:underline">
                            View Timeline
                          </Link>
                        )}
                      </td>
                      <td>
                        <span className="text-[11px] font-semibold text-[var(--text-secondary)] bg-[var(--bg-elevated)] border border-[var(--color-border)] px-2 py-0.5 rounded">
                          {scan.category}
                        </span>
                      </td>
                      <td className="text-[var(--text-primary)] font-medium">
                        {scan.scannedBy || 'Inspector'}
                      </td>
                      <td className="text-[var(--text-secondary)]">
                        {format(new Date(scan.createdAt), 'dd MMM yyyy')}
                        <div className="text-[10px] text-[var(--text-secondary)]/70">{format(new Date(scan.createdAt), 'HH:mm')}</div>
                      </td>
                      <td>
                        <StatusBadge status={status} size="sm" />
                      </td>
                      <td>
                        {scan.summary ? (
                          <div className="text-[11px] space-y-0.5">
                            {failedCount > 0 && (
                              <div className="text-red-700 dark:text-red-300 font-semibold">{failedCount} Failed Check(s)</div>
                            )}
                            {reviewCount > 0 && (
                              <div className="text-amber-700 dark:text-amber-300 font-semibold">{reviewCount} Need Review</div>
                            )}
                            {failedCount === 0 && reviewCount === 0 && (
                              <div className="text-emerald-700 dark:text-emerald-300 font-semibold">100% Passed</div>
                            )}
                          </div>
                        ) : (
                          <span className="text-[var(--text-secondary)]">—</span>
                        )}
                      </td>
                      <td>
                        <div className="flex items-center gap-2">
                          <Link
                            to={`/result/${scan.assessmentId || scan.scanId}`}
                            className="btn btn-secondary btn-sm text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
                            id={`view-${scan.scanId}`}
                          >
                            <Eye className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
                            View
                          </Link>
                          <button
                            onClick={() => handleDownload(scan)}
                            disabled={downloadingId === scan.scanId}
                            className="btn btn-secondary btn-sm text-xs font-semibold"
                            id={`download-${scan.scanId}`}
                          >
                            <Download className="w-3.5 h-3.5" />
                            {downloadingId === scan.scanId ? '…' : 'PDF'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
