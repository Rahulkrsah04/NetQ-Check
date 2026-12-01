// ============================================================
// NetQ Check — Legal Metrology Product Inspection Portal
// Inspection-centric dashboard using real repository records
// ============================================================

import React from 'react';
import { Link } from 'react-router-dom';
import {
  Camera,
  ClipboardList,
  CheckCircle,
  XCircle,
  AlertTriangle,
  Eye,
  ArrowRight,
  Clock,
} from 'lucide-react';
import { format } from 'date-fns';
import { StatusBadge } from '../components/ui/StatusBadge';
import { getDashboardMetrics } from '../services/analytics/dashboardAnalyticsService';
import { getAllScans } from '../services/repositories/scanRepository';
import { getAllAssessments } from '../services/repositories/assessmentRepository';
import { getAllProducts } from '../services/repositories/productRepository';
import { useAuth } from '../contexts/AuthContext';

function resolveFieldText(field, fallback = '—') {
  if (field === null || field === undefined) return fallback;
  if (typeof field === 'object') {
    const candidate = field.value ?? field.normalizedValue ?? field.originalValue;
    return candidate && String(candidate).trim() !== '' ? String(candidate).trim() : fallback;
  }
  const str = String(field).trim();
  return str !== '' ? str : fallback;
}

export default function Dashboard() {
  const { user } = useAuth();
  const metrics = getDashboardMetrics();
  const scans = getAllScans();
  const assessments = getAllAssessments();
  const products = getAllProducts();

  const inspectionRecords = scans.map((scan) => {
    const assessment = assessments.find((a) => String(a.scanId) === String(scan.scanId));
    const product = products.find((p) => String(p.productId) === String(scan.productId));

    const productName =
      resolveFieldText(product?.productName, '') ||
      resolveFieldText(scan.normalizedData?.productName, '') ||
      resolveFieldText(scan.rawOCRData?.productName, '') ||
      'Unlabeled Package';

    const brand =
      resolveFieldText(scan.normalizedData?.brand, '') ||
      resolveFieldText(product?.brand, '') ||
      '—';

    const status = assessment?.overallStatus || scan.status || 'NEEDS_REVIEW';

    return {
      scanId: scan.scanId,
      assessmentId: assessment?.assessmentId || scan.assessmentId || scan.scanId,
      productName,
      brand,
      createdAt: scan.createdAt,
      status,
    };
  });

  const recentInspections = inspectionRecords.slice(0, 8);
  const pendingReviews = inspectionRecords.filter((item) => item.status === 'NEEDS_REVIEW');

  const summaryCards = [
    {
      label: 'Total Inspections',
      value: metrics.totalInspections,
      icon: ClipboardList,
      iconClass: 'bg-[#0F766E]/10 dark:bg-[#0F766E]/25 text-[#0F766E] dark:text-[#2DD4BF] border border-[#0F766E]/25',
    },
    {
      label: 'Compliant',
      value: metrics.compliantCount,
      icon: CheckCircle,
      iconClass: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/60',
    },
    {
      label: 'Non-Compliant',
      value: metrics.nonCompliantCount,
      icon: XCircle,
      iconClass: 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300 border border-red-200 dark:border-red-800/60',
    },
    {
      label: 'Needs Review',
      value: metrics.needsReviewCount,
      icon: AlertTriangle,
      iconClass: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60',
    },
  ];

  return (
    <div className="animate-fade-in space-y-6">
      {/* Page Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Inspection Overview</h1>
          <p className="page-desc">
            Monitor product inspections and review compliance results.
            {user?.role ? ` · ${user.role}` : ''}
          </p>
        </div>

        <Link
          to="/scan"
          id="dashboard-scan-btn"
          className="btn btn-primary shadow-sm flex items-center gap-2"
        >
          <Camera className="w-4 h-4" />
          Start New Inspection
        </Link>
      </div>

      {/* Compact Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {summaryCards.map((card) => (
          <div key={card.label} className="stat-card card py-4">
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="stat-label">{card.label}</div>
                <div className="stat-value mt-1">{card.value}</div>
              </div>
              <div className={`stat-icon ${card.iconClass}`}>
                <card.icon className="w-5 h-5" />
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Main Section: Recent Inspections */}
      <div className="card">
        <div className="flex items-center justify-between gap-3 mb-4 flex-wrap">
          <div>
            <h2 className="section-title text-base">Recent Inspections</h2>
            <p className="section-subtitle">Latest commodity compliance records</p>
          </div>
          <Link to="/history" className="btn btn-secondary btn-sm flex items-center gap-1.5">
            Inspection History
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        {recentInspections.length === 0 ? (
          <div className="text-center py-12 border border-dashed border-[var(--color-border)] rounded-lg bg-[var(--bg-secondary)]">
            <ClipboardList className="w-9 h-9 text-[var(--text-secondary)]/60 mx-auto mb-2.5" />
            <h3 className="font-semibold text-[var(--text-primary)] text-sm">No inspections recorded yet</h3>
            <p className="text-xs text-[var(--text-secondary)] mt-1 mb-4 max-w-sm mx-auto">
              Start a new label inspection to extract declarations and record a compliance assessment.
            </p>
            <Link to="/scan" className="btn btn-primary btn-sm">
              Start New Inspection
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto -mx-6 px-6">
            <table className="data-table text-xs">
              <thead>
                <tr>
                  <th>Product Name</th>
                  <th>Brand</th>
                  <th>Inspection ID</th>
                  <th>Inspection Date</th>
                  <th>Compliance Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {recentInspections.map((item) => (
                  <tr key={item.scanId}>
                    <td className="font-semibold text-[var(--text-primary)]">{item.productName}</td>
                    <td className="text-[var(--text-secondary)]">{item.brand}</td>
                    <td className="font-mono text-[var(--text-primary)] font-semibold whitespace-nowrap">{item.scanId}</td>
                    <td className="text-[var(--text-secondary)] whitespace-nowrap">
                      {item.createdAt ? format(new Date(item.createdAt), 'dd MMM yyyy, HH:mm') : '—'}
                    </td>
                    <td>
                      <StatusBadge status={item.status} size="sm" />
                    </td>
                    <td>
                      <Link
                        to={`/result/${item.assessmentId}`}
                        className="inline-flex items-center gap-1 text-xs text-[#0F766E] dark:text-[#2DD4BF] hover:underline font-semibold whitespace-nowrap"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        View Details
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Pending Reviews Section */}
      <div className="card">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="section-title text-base">Pending Reviews</h2>
            <p className="section-subtitle">Inspections requiring manual review</p>
          </div>
          <span className="text-xs font-mono font-semibold px-2 py-0.5 rounded bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60">
            {pendingReviews.length}
          </span>
        </div>

        {pendingReviews.length === 0 ? (
          <div className="text-center py-8 border border-dashed border-[var(--color-border)] rounded-lg bg-[var(--bg-secondary)]">
            <Clock className="w-7 h-7 text-[var(--text-secondary)]/60 mx-auto mb-2" />
            <p className="text-xs font-medium text-[var(--text-primary)]">No pending reviews</p>
            <p className="text-[11px] text-[var(--text-secondary)] mt-1">
              All recorded inspections have completed status determinations.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            {pendingReviews.slice(0, 6).map((item) => (
              <div
                key={item.scanId}
                className="p-3 rounded-lg border border-[var(--color-border)] bg-[var(--bg-secondary)] flex items-center justify-between gap-3"
              >
                <div className="min-w-0 space-y-1">
                  <div className="text-xs font-semibold text-[var(--text-primary)] truncate">
                    {item.productName}
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge status={item.status} size="sm" />
                    <span className="text-[11px] font-mono text-[var(--text-secondary)]">{item.scanId}</span>
                  </div>
                </div>
                <Link
                  to={`/result/${item.assessmentId}`}
                  className="btn btn-secondary btn-sm text-xs flex-shrink-0"
                >
                  Review
                </Link>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
