// ============================================================
// NetQ Check — PDF Report Service (Phase 3)
// Generates downloadable PDF compliance reports using jsPDF (deferred dynamic import)
// ============================================================

import { getStatusConfig } from './complianceEngine.js';
import { buildAuthedFetchOptions } from './auth/sessionToken.js';
import { getPythonBackendUrl } from './compliance/pythonComplianceService.js';

/**
 * Extracts canonical/display string from a declaration field object or primitive.
 */
function resolveDeclarationText(fieldObj) {
  if (fieldObj === null || fieldObj === undefined) return null;
  if (typeof fieldObj === 'string' || typeof fieldObj === 'number') {
    const str = String(fieldObj).trim();
    return str !== '' ? str : null;
  }
  if (typeof fieldObj !== 'object') return null;

  const candidates = [
    fieldObj.normalizedValue,
    fieldObj.value,
    fieldObj.rawValue,
    fieldObj.extractedValue,
    fieldObj.observedValue,
    fieldObj.originalValue,
  ];
  for (const cand of candidates) {
    if (cand !== null && cand !== undefined && String(cand).trim() !== '') {
      return String(cand).trim();
    }
  }
  return null;
}

/**
 * Merges final normalized declarations, extractedData, and compliance checklist checks
 * into one unified dictionary so the PDF Product Summary and Detailed Checklist never diverge.
 * @param {Object} params
 * @returns {Object}
 */
export function buildUnifiedPdfDeclarations({
  extractedData = {},
  normalizedData = {},
  complianceResults = [],
} = {}) {
  const unified = {};
  const keys = new Set([
    'productName',
    'brand',
    'netQuantity',
    'mrp',
    'unitSalePrice',
    'manufacturer',
    'manufactureDate',
    'expiryDate',
    'consumerCare',
    'countryOfOrigin',
    ...Object.keys(extractedData || {}),
    ...Object.keys(normalizedData || {}),
  ]);

  const checkByKey = {};
  (complianceResults || []).forEach((chk) => {
    if (!chk || typeof chk !== 'object') return;
    const key = chk.dataKey || chk.fieldName;
    if (key && !checkByKey[key]) {
      checkByKey[key] = chk;
    }
  });

  keys.forEach((key) => {
    const ext = extractedData?.[key];
    const norm = normalizedData?.[key];
    const chk = checkByKey[key];

    const extObj = typeof ext === 'object' && ext !== null ? ext : (ext ? { value: ext, confidence: 0.9 } : null);
    const normObj = typeof norm === 'object' && norm !== null ? norm : (norm ? { value: norm, normalizedValue: norm, confidence: 0.9 } : null);

    // Prefer final normalized object -> extracted object -> compliance check fallback
    const base = {
      ...(extObj || {}),
      ...(normObj || {}),
    };

    const chkRejected = Boolean(chk?.rejectedAsNoise);
    const baseRejected = Boolean(base.rejectedAsNoise || base.status === 'REJECTED_NOISE');
    const rejectedAsNoise = chkRejected || baseRejected;

    const chkManualOverride = Boolean(chk?.manualOverride);
    const manualOverride = chkManualOverride || Boolean(base.manualOverride || base.isManualEdit);

    const resolvedVal = rejectedAsNoise
      ? null
      : (resolveDeclarationText(normObj) ??
        resolveDeclarationText(extObj) ??
        (chk ? resolveDeclarationText({ normalizedValue: chk.normalizedValue, extractedValue: chk.extractedValue, observedValue: chk.observedValue, value: chk.value }) : null));

    const chkNeedsReview = chk?.status === 'REVIEW' || Boolean(chk?.manualVerificationRequired);
    const baseNeedsReview = Boolean(base.manualVerificationRequired) || base.status === 'NEEDS_REVIEW';
    const manualVerificationRequired = manualOverride
      ? Boolean(base.manualVerificationRequired || chk?.manualVerificationRequired)
      : (baseNeedsReview || chkNeedsReview);

    const confidence =
      typeof base.confidence === 'number'
        ? base.confidence
        : (typeof chk?.confidence === 'number' ? chk.confidence : null);

    unified[key] = {
      ...base,
      value: resolvedVal,
      normalizedValue: resolvedVal ?? base.normalizedValue ?? null,
      confidence,
      rejectedAsNoise,
      manualOverride,
      manualVerificationRequired,
      status: rejectedAsNoise
        ? 'REJECTED_NOISE'
        : (!resolvedVal
            ? 'NOT_DETECTED'
            : (manualVerificationRequired ? 'NEEDS_REVIEW' : (manualOverride ? 'MANUALLY_VERIFIED' : (base.status || 'DETECTED')))),
    };
  });

  return unified;
}

/**
 * Formats a declaration field for the PDF Product Information section,
 * explicitly distinguishing verified, unverified (manual review), rejected noise,
 * and missing declarations.
 * @param {Object|string|null|undefined} fieldObj
 * @returns {string}
 */
export function formatPdfDeclarationValue(fieldObj) {
  if (fieldObj === null || fieldObj === undefined) {
    return 'Missing / Not Detected';
  }
  if (typeof fieldObj === 'string' || typeof fieldObj === 'number') {
    const str = String(fieldObj).trim();
    return str !== '' ? `${str} [Verified]` : 'Missing / Not Detected';
  }
  if (typeof fieldObj !== 'object') {
    return 'Missing / Not Detected';
  }
  if (fieldObj.rejectedAsNoise || fieldObj.status === 'REJECTED_NOISE') {
    return 'Not Detected (Rejected OCR Noise)';
  }

  // Strictly respect explicit rejection or empty primary value when normalized/raw aren't merely missing .value
  const primaryText =
    fieldObj.value !== null && fieldObj.value !== undefined && String(fieldObj.value).trim() !== ''
      ? String(fieldObj.value).trim()
      : null;
  const fallbackText =
    primaryText === null && fieldObj.status !== 'NOT_DETECTED'
      ? (fieldObj.normalizedValue !== null && fieldObj.normalizedValue !== undefined && String(fieldObj.normalizedValue).trim() !== ''
          ? String(fieldObj.normalizedValue).trim()
          : (fieldObj.rawValue !== null && fieldObj.rawValue !== undefined && String(fieldObj.rawValue).trim() !== ''
              ? String(fieldObj.rawValue).trim()
              : null))
      : null;
  const displayText = primaryText ?? fallbackText;

  if (!displayText) {
    return 'Missing / Not Detected';
  }

  const conf = typeof fieldObj.confidence === 'number' ? fieldObj.confidence : null;
  const needsReview =
    Boolean(fieldObj.manualVerificationRequired) ||
    fieldObj.status === 'NEEDS_REVIEW' ||
    fieldObj.status === 'REVIEW' ||
    (conf !== null && conf > 0 && conf < 0.75);

  if (needsReview) {
    return `${displayText} [Needs Manual Review]`;
  }
  return `${displayText} [Verified]`;
}

/**
 * Builds the jsPDF document for a compliance screening report without saving to disk.
 * @param {Object} reportData
 * @returns {Promise<{ pdf: Object, filename: string }>}
 */
export async function createPDFReportDocument(reportData) {
  const { scan, extractedData, normalizedData, complianceResults, summary, overallStatus, category, audit, images = [] } = reportData;
  const unifiedDeclarations = buildUnifiedPdfDeclarations({
    extractedData,
    normalizedData: normalizedData || audit?.normalizedData || scan?.normalizedData,
    complianceResults,
  });

  // Dynamically load jsPDF on-demand to avoid bundling ~391 KB into initial page load
  let jsPDF;
  try {
    const jsPDFModule = await import('jspdf');
    jsPDF = typeof jsPDFModule.jsPDF === 'function'
      ? jsPDFModule.jsPDF
      : (typeof jsPDFModule.default === 'function'
          ? jsPDFModule.default
          : jsPDFModule.default?.jsPDF || jsPDFModule);
  } catch (err) {
    console.error('Failed to load PDF generation engine (jsPDF):', err);
    throw new Error('Unable to initialize PDF generation service. Please check network connectivity and try again.');
  }

  const pdf = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
  const pageW = pdf.internal.pageSize.getWidth();
  const pageH = pdf.internal.pageSize.getHeight();
  const margin = 15;
  const contentW = pageW - margin * 2;
  let y = margin;

  // ----------------------------------------
  // Helper functions
  // ----------------------------------------
  const addText = (text, x, yPos, opts = {}) => {
    pdf.setFont('helvetica', opts.style || 'normal');
    pdf.setFontSize(opts.size || 10);
    pdf.setTextColor(...(opts.color || [23, 32, 51]));
    pdf.text(text, x, yPos);
  };

  const addLine = (y1, color = [226, 232, 240]) => {
    pdf.setDrawColor(...color);
    pdf.setLineWidth(0.3);
    pdf.line(margin, y1, pageW - margin, y1);
  };

  const addRect = (x, y1, w, h, fillColor, borderColor) => {
    if (fillColor) { pdf.setFillColor(...fillColor); pdf.rect(x, y1, w, h, 'F'); }
    if (borderColor) { pdf.setDrawColor(...borderColor); pdf.setLineWidth(0.3); pdf.rect(x, y1, w, h, 'S'); }
  };

  // ----------------------------------------
  // Header Band (Deep Teal & Navy)
  // ----------------------------------------
  addRect(0, 0, pageW, 22, [23, 32, 51]);
  addText('NetQ Check', margin, 10, { size: 14, style: 'bold', color: [255, 255, 255] });
  addText('Scan. Verify. Comply.', margin, 16, { size: 8, color: [148, 163, 184] });
  
  pdf.setFontSize(9);
  pdf.setFont('helvetica', 'bold');
  pdf.setTextColor(15, 118, 110);
  pdf.text('COMPLIANCE SCREENING ASSESSMENT REPORT', pageW - margin, 12, { align: 'right' });

  y = 30;

  // ----------------------------------------
  // Report Audit Metadata
  // ----------------------------------------
  addText(`Assessment ID: ${audit?.assessmentId || 'ASM-' + Date.now()}`, margin, y, { size: 8, color: [107, 114, 128] });
  pdf.setFontSize(8);
  pdf.setFont('helvetica', 'normal');
  pdf.setTextColor(107, 114, 128);
  pdf.text(`Rule Set: ${audit?.ruleSetVersion || 'PC_RULES_2011_V1'} · Generated: ${new Date().toLocaleString('en-IN')}`, pageW - margin, y, { align: 'right' });
  y += 8;
  addLine(y);
  y += 6;

  // ----------------------------------------
  // Overall Status Banner
  // ----------------------------------------
  const statusConfig = getStatusConfig(overallStatus);
  const bannerColor = overallStatus === 'COMPLIANT' ? [22, 163, 74]
    : overallStatus === 'NON_COMPLIANT' ? [220, 38, 38] : [217, 119, 6];
  const bannerLight = overallStatus === 'COMPLIANT' ? [240, 253, 244]
    : overallStatus === 'NON_COMPLIANT' ? [254, 242, 242] : [254, 243, 199];

  addRect(margin, y, contentW, 14, bannerLight, bannerColor);
  addText('Overall Screening Result:', margin + 3, y + 6, { size: 9, color: [55, 65, 81] });
  addText(statusConfig.label.toUpperCase(), margin + 50, y + 6, { size: 10, style: 'bold', color: bannerColor });
  
  pdf.setFontSize(9);
  pdf.setFont('helvetica', 'normal');
  pdf.setTextColor(55, 65, 81);
  pdf.text(`${summary?.pass || 0} of ${summary?.applicable || summary?.total || 0} applicable checks passed`, pageW - margin - 3, y + 6, { align: 'right' });
  y += 20;

  // ----------------------------------------
  // Product Information
  // ----------------------------------------
  addText('PRODUCT & CATEGORY INFORMATION', margin, y, { size: 9, style: 'bold', color: [15, 118, 110] });
  y += 5;
  addLine(y);
  y += 5;

  const infoRows = [
    ['Product Name', formatPdfDeclarationValue(unifiedDeclarations.productName)],
    ['Brand', formatPdfDeclarationValue(unifiedDeclarations.brand)],
    ['Commodity Category', category?.name || 'General Packaged Commodity'],
    ['Net Quantity', formatPdfDeclarationValue(unifiedDeclarations.netQuantity)],
    ['MRP', formatPdfDeclarationValue(unifiedDeclarations.mrp)],
    ['Manufacturer / Importer', formatPdfDeclarationValue(unifiedDeclarations.manufacturer)],
    ['Manufacturing Date', formatPdfDeclarationValue(unifiedDeclarations.manufactureDate)],
    ['Expiry / Best Before', formatPdfDeclarationValue(unifiedDeclarations.expiryDate)],
    ['Consumer Care Helpline', formatPdfDeclarationValue(unifiedDeclarations.consumerCare)],
    ['Country of Origin', formatPdfDeclarationValue(unifiedDeclarations.countryOfOrigin)],
  ];

  infoRows.forEach(([label, val], i) => {
    if (i % 2 === 0) addRect(margin, y - 1, contentW, 7, [247, 250, 250]);
    addText(label + ':', margin + 2, y + 4, { size: 8.5, style: 'bold', color: [55, 65, 81] });
    addText(val, margin + 50, y + 4, { size: 8.5, color: [23, 32, 51] });
    y += 7;
  });
  y += 4;

  // ----------------------------------------
  // Compliance Checklist
  // ----------------------------------------
  addText('DETAILED REQUIREMENT CHECKLIST', margin, y, { size: 9, style: 'bold', color: [15, 118, 110] });
  y += 5;
  addLine(y);
  y += 5;

  // Table header
  addRect(margin, y, contentW, 7, [15, 118, 110]);
  pdf.setFont('helvetica', 'bold');
  pdf.setFontSize(8);
  pdf.setTextColor(255, 255, 255);
  pdf.text('Requirement', margin + 2, y + 5);
  pdf.text('Extracted Value', margin + 65, y + 5);
  pdf.text('Status', margin + 130, y + 5);
  y += 9;

  (complianceResults || []).forEach((result, i) => {
    const rowColor = i % 2 === 0 ? [255, 255, 255] : [247, 250, 250];
    addRect(margin, y, contentW, 7, rowColor);

    const statusColor = result.status === 'PASS' ? [22, 163, 74]
      : result.status === 'FAIL' ? [220, 38, 38]
      : result.status === 'REVIEW' ? [217, 119, 6] : [107, 114, 128];

    const checkKey = result.dataKey || result.fieldName;
    const summaryFallback = checkKey ? unifiedDeclarations?.[checkKey]?.value : null;
    const checklistDisplay = result.rejectedAsNoise
      ? 'Not Detected (Rejected OCR Noise)'
      : (result.normalizedValue || result.extractedValue || result.observedValue || result.value || summaryFallback || 'Not Detected');

    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(8);
    pdf.setTextColor(23, 32, 51);
    pdf.text(truncate(result.requirementName || result.requirement, 35), margin + 2, y + 5);
    pdf.text(truncate(checklistDisplay, 30), margin + 65, y + 5);

    pdf.setFont('helvetica', 'bold');
    pdf.setTextColor(...statusColor);
    pdf.text(result.status, margin + 130, y + 5);

    y += 7;

    // Add new page if needed
    if (y > pageH - 30) {
      pdf.addPage();
      y = margin;
    }
  });
  y += 5;

  // ----------------------------------------
  // Summary Stats
  // ----------------------------------------
  if (y > pageH - 55) {
    pdf.addPage();
    y = margin;
  }
  const statsY = y;
  const boxW = contentW / 4;
  const statItems = [
    { label: 'Total Applicable', val: summary?.applicable || summary?.total || 0, color: [23, 32, 51] },
    { label: 'Passed', val: summary?.pass || 0, color: [22, 163, 74] },
    { label: 'Failed', val: summary?.fail || 0, color: [220, 38, 38] },
    { label: 'Needs Review', val: summary?.review || 0, color: [217, 119, 6] },
  ];

  statItems.forEach((stat, i) => {
    const bx = margin + i * boxW;
    addRect(bx, statsY, boxW - 2, 16, [247, 250, 250], [226, 232, 240]);
    pdf.setFont('helvetica', 'bold');
    pdf.setFontSize(14);
    pdf.setTextColor(...stat.color);
    pdf.text(String(stat.val), bx + (boxW - 2) / 2, statsY + 9, { align: 'center' });
    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(7);
    pdf.setTextColor(107, 114, 128);
    pdf.text(stat.label, bx + (boxW - 2) / 2, statsY + 14, { align: 'center' });
  });
  y = statsY + 22;

  // ----------------------------------------
  // Legal Disclaimer
  // ----------------------------------------
  if (y > pageH - 30) { pdf.addPage(); y = margin; }
  addLine(y);
  y += 5;
  addRect(margin, y, contentW, 14, [254, 252, 232], [253, 224, 71]);
  pdf.setFont('helvetica', 'normal');
  pdf.setFontSize(7);
  pdf.setTextColor(113, 63, 18);
  const disclaimer = 'LEGAL DISCLAIMER: This automated assessment is a preliminary compliance screening based on available product information and applicable configured requirements under the Legal Metrology (Packaged Commodities) Rules, 2011. Final legal determination requires verification by the appropriate authority or qualified professional.';
  const lines = pdf.splitTextToSize(disclaimer, contentW - 6);
  pdf.text(lines, margin + 3, y + 5);
  y += 18;

  // Attach original stored evidence photos on dedicated pages. Only use the
  // authenticated image endpoint, never arbitrary URLs supplied by OCR data.
  for (const image of images.slice(0, 12)) {
    pdf.addPage();
    addText('Supporting photograph', margin, 18, { size: 14, style: 'bold' });
    addText(String(image.imageType || 'Label evidence'), margin, 25, { size: 10 });
    const imageId = image.imageId;
    const idLines = pdf.splitTextToSize('Evidence ID: ' + String(imageId || 'Not available'), contentW);
    pdf.text(idLines, margin, 32);
    const top = 32 + idLines.length * 5;
    try {
      if (!imageId || typeof document === 'undefined') throw new Error('Original photo unavailable');
      const response = await fetch(`${getPythonBackendUrl()}/api/images/${encodeURIComponent(imageId)}`, buildAuthedFetchOptions());
      if (!response.ok) throw new Error('Original photo unavailable');
      const bitmap = await createImageBitmap(await response.blob());
      try {
        const canvas = document.createElement('canvas');
        const scale = Math.min(1, 1400 / Math.max(bitmap.width, bitmap.height));
        canvas.width = Math.max(1, Math.round(bitmap.width * scale));
        canvas.height = Math.max(1, Math.round(bitmap.height * scale));
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        const factor = Math.min(contentW / canvas.width, (pageH - top - 26) / canvas.height);
        pdf.addImage(canvas.toDataURL('image/jpeg', 0.85), 'JPEG', margin, top,
          canvas.width * factor, canvas.height * factor);
      } finally { bitmap.close(); }
    } catch {
      addText('Photograph could not be retrieved. Refer to the inspection evidence inventory.', margin, top + 5, { size: 8 });
    }
  }

  // Repeat page numbering for every page of the report.
  const totalPages = pdf.getNumberOfPages();
  for (let page = 1; page <= totalPages; page++) {
    pdf.setPage(page);
    addLine(pageH - 10);
    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(7);
    pdf.setTextColor(107, 114, 128);
    pdf.text('NetQ Check — Scan. Verify. Comply. (Engine v3.0.0)', margin, pageH - 6);
    pdf.text(`Page ${page} of ${totalPages}`, pageW - margin, pageH - 6, { align: 'right' });
  }

  const filename = `NetQCheck_ScreeningReport_${scan?.id || scan?.scanId || Date.now()}.pdf`;
  return { pdf, filename };
}

/**
 * Generate and download a PDF compliance screening report
 * @param {Object} reportData
 */
export async function generatePDFReport(reportData) {
  const { pdf, filename } = await createPDFReportDocument(reportData);
  pdf.save(filename);
  return filename;
}

function truncate(str, maxLen) {
  if (!str) return '';
  return str.length > maxLen ? str.substring(0, maxLen - 2) + '…' : str;
}
