import { useState, useCallback, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Camera, Upload, Info, AlertCircle, CheckCircle, PlayCircle, ArrowRight, PackageCheck, ShieldAlert, AlertTriangle } from 'lucide-react';
import { UploadBox } from '../components/ui/UploadBox';
import LiveCameraScanner from '../components/camera/LiveCameraScanner';
import { ProgressStepper, ConfidenceBar } from '../components/ui/ProgressStepper';
import Button from '../components/ui/Button';
import ImageGallery from '../components/evidence/ImageGallery';
import { useOCR } from '../hooks/useOCR';
import { PRODUCT_CATEGORIES, detectCategoryFromText } from '../services/ruleEngine/productCategories';
import { scoreProductMatches } from '../services/products/productMatcher';
import {
  analyzeImageQuality,
  collectImageQualityWarnings,
  evaluateUnreadableScanGuidance,
  buildImageQualityContext,
} from '../services/imageProcessing/imageQualityAnalyzer';
import { preprocessImage, evaluateOcrSharpenRetry, shouldRunSharpenRetry, rotateImageFile } from '../services/imageProcessing/imagePreprocessor';
import { runPythonOcrPipeline } from '../services/ocr/pythonOcrPipelineService';
import {
  evaluateComplianceWithPython,
  fetchProductsFromSQLite,
  persistInspectionToSQLite,
} from '../services/compliance/pythonComplianceService';
import { detectBarcodes } from '../services/barcode/barcodeService';
import { fuseMultiImageScan, resolveDeclarationDisplayState } from '../services/inspection/dataFusionService';
import { attachVisualEvidence, calculateEvidenceCoverage } from '../services/evidence/evidenceMapperService';
import { registerManagedImage, releaseManagedImage, releaseAllManagedImages } from '../services/evidence/imageLifecycleStore';
import {
  saveActiveScanSession,
  loadActiveScanSession,
  clearActiveScanSession,
  createSerializableImageThumbnail,
} from '../services/inspection/scanSessionService';
import { useAuth } from '../contexts/AuthContext';
import { getUiPreferences } from '../services/preferences/uiPreferences';
import toast from 'react-hot-toast';

const PROCESS_STEPS = [
  'Upload Validation',
  'Image Quality Analysis',
  'Image Preprocessing',
  'OCR Extraction',
  'Declaration Detection',
  'Barcode / QR Detection',
  'Data Fusion',
  'Compliance Assessment',
];

const DEMO_SAMPLES = [
  { id: 'sample-rice', label: 'Compliant: ABC Rice', file: 'rice_label.png', category: 'FOOD_GROCERY', bg: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/60 hover:bg-emerald-50 dark:bg-emerald-950/50' },
  { id: 'sample-soap', label: 'Non-Compliant: FreshGlow Soap', file: 'soap_label.png', category: 'COSMETICS', bg: 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300 border-red-200 dark:border-red-800/60 hover:bg-red-50 dark:bg-red-950/50' },
  { id: 'sample-oil', label: 'Needs Review: SunPure Oil', file: 'oil_label.png', category: 'FOOD_GROCERY', bg: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800/60 hover:bg-amber-50 dark:bg-amber-950/50' },
  { id: 'sample-conflict', label: 'Scenario 4: Conflicting MRP (Front: ₹120 vs Back: ₹125)', file: 'conflict_mrp_label.png', category: 'FOOD_GROCERY', bg: 'bg-[var(--bg-elevated)] text-[var(--text-primary)] border-[var(--color-border)] hover:bg-[var(--color-border)]' },
];

const FIELD_LABELS = {
  productName: 'Product Name',
  brand: 'Brand',
  netQuantity: 'Net Quantity',
  mrp: 'MRP',
  manufacturer: 'Manufacturer / Packer',
  manufactureDate: 'Manufacturing Date',
  expiryDate: 'Best Before / Expiry Date',
  consumerCare: 'Consumer Care Details',
  batchNumber: 'Batch / Lot Number',
  countryOfOrigin: 'Country of Origin',
  unitSalePrice: 'Unit Sale Price (USP)',
};

const LABEL_TYPES = ['Front Label', 'Back Label', 'Side Label', 'Top / Bottom', 'Other'];

export default function ScanProduct() {
  const [activeTab, setActiveTab] = useState('upload'); // 'upload' | 'capture'
  const [labelImages, setLabelImages] = useState([]); // List of image objects
  const [nextImageType, setNextImageType] = useState('Front Label');
  const [editedData, setEditedData] = useState({});
  const [selectedCategory, setSelectedCategory] = useState('GENERAL_PACKAGED');
  const [matchedProducts, setMatchedProducts] = useState([]);
  const [selectedProductId, setSelectedProductId] = useState(null);
  const [isCreatingNewProduct, setIsCreatingNewProduct] = useState(false);
  const [analysisProgress, setAnalysisProgress] = useState(null);
  const [fusionResult, setFusionResult] = useState(null);
  const [qualityWarnings, setQualityWarnings] = useState([]);
  const [unreadableGuidance, setUnreadableGuidance] = useState(null);
  const [barcodeResults, setBarcodeResults] = useState([]);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [combinedRawText, setCombinedRawText] = useState('');
  const [preprocessMode, setPreprocessMode] = useState(() => getUiPreferences().defaultOcrEngine); // 'python_opencv' | 'browser_js'
  const [pythonBackendError, setPythonBackendError] = useState(null);
  const [preprocessReport, setPreprocessReport] = useState([]);
  const [isSubmittingCompliance, setIsSubmittingCompliance] = useState(false);
  const [complianceSubmitError, setComplianceSubmitError] = useState(null);
  const pendingSubmissionRef = useRef(null);

  const { processing, ocrResult, error, stage, startScan, reset } = useOCR();
  const { user, demoAuthEnabled } = useAuth();
  const navigate = useNavigate();

  // Track all created blob URLs to ensure clean lifecycle revocation and prevent browser memory leaks
  const createdBlobUrlsRef = useRef(new Set());
  const activeScanIdRef = useRef(0);
  const activeAbortRef = useRef(null);
  const ocrExtractCacheRef = useRef(new Map());
  const isMountedRef = useRef(true);

  const cancelActiveScan = useCallback(() => {
    activeScanIdRef.current++;
    if (activeAbortRef.current) {
      try {
        activeAbortRef.current.abort();
      } catch {
        // Ignore abort controller errors during cancellation
      }
      activeAbortRef.current = null;
    }
  }, []);

  const createTrackedBlobUrl = useCallback((blobOrFile) => {
    if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      return '';
    }
    const url = URL.createObjectURL(blobOrFile);
    createdBlobUrlsRef.current.add(url);
    return url;
  }, []);

  const revokeTrackedBlobUrl = useCallback((url) => {
    if (!url || typeof url !== 'string' || !url.startsWith('blob:')) return;
    if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // Ignore blob URL revocation error
      }
    }
    createdBlobUrlsRef.current.delete(url);
  }, []);

  const revokeAllTrackedBlobUrls = useCallback(() => {
    if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      createdBlobUrlsRef.current.forEach(url => {
        try {
          URL.revokeObjectURL(url);
        } catch {
          // Ignore blob URL revocation error
        }
      });
    }
    createdBlobUrlsRef.current.clear();
  }, []);

  // Abort any active scan on component unmount; managed image URLs stay alive for ComplianceResult EvidenceViewer
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      cancelActiveScan();
    };
  }, [cancelActiveScan]);

  const handleAddImage = useCallback(async (file, imageType = nextImageType, isDemoPreset = false) => {
    const quality = await analyzeImageQuality(file);
    if (quality?.metrics?.isUnavailable) {
      const msg = `Unable to decode "${file?.name || 'uploaded file'}". File may be corrupted or not a supported image.`;
      setPythonBackendError(msg);
      toast.error(msg);
      return null;
    }

    const imageId = `IMG-${Date.now()}-${Math.floor(Math.random() * 1000)}`;
    const previewDataUrl = await createSerializableImageThumbnail(file, 600, 0.75);
    const preview = registerManagedImage(imageId, file, previewDataUrl) || createTrackedBlobUrl(file);

    const imageObj = {
      imageId,
      file,
      fileName: file.name,
      fileSize: file.size,
      imageType,
      preview,
      previewDataUrl: previewDataUrl || preview,
      url: preview,
      quality,
      qualityScore: quality.score,
      qualityStatus: quality.quality,
      createdAt: new Date().toISOString(),
      isDemoPreset: isDemoPreset,
    };

    setLabelImages(prev => [...prev, imageObj]);
    const addedWarnings = collectImageQualityWarnings([imageObj]);
    if (addedWarnings.length > 0) {
      setQualityWarnings(prev => Array.from(new Set([...prev, ...addedWarnings])));
    }
    toast.success(`Added ${imageType} (${quality.quality} quality)`);
    return imageObj;
  }, [nextImageType, createTrackedBlobUrl]);

  // Restore active scan session from sessionStorage on mount (BUG-01)
  useEffect(() => {
    const saved = loadActiveScanSession();
    if (saved && Array.isArray(saved.labelImages) && saved.labelImages.length > 0) {
      setLabelImages(saved.labelImages);
      if (saved.fusionResult) setFusionResult(saved.fusionResult);
      if (saved.editedData) setEditedData(saved.editedData);
      if (saved.selectedCategory) setSelectedCategory(saved.selectedCategory);
      if (saved.combinedRawText) setCombinedRawText(saved.combinedRawText);
      if (saved.qualityWarnings) setQualityWarnings(saved.qualityWarnings);
      if (saved.barcodeResults) setBarcodeResults(saved.barcodeResults);
      toast.success('Restored active inspection session', { id: 'session-restore' });
    }
  }, []);

  // Sync active scan session to sessionStorage whenever state updates
  useEffect(() => {
    if (labelImages.length > 0) {
      saveActiveScanSession({
        labelImages,
        fusionResult,
        editedData,
        selectedCategory,
        combinedRawText,
        qualityWarnings,
        barcodeResults,
      });
    }
  }, [labelImages, fusionResult, editedData, selectedCategory, combinedRawText, qualityWarnings, barcodeResults]);

  const handleInstantScanFromCamera = async (file, imageType) => {
    const preview = createTrackedBlobUrl(file);
    const quality = await analyzeImageQuality(file);
    const previewDataUrl = await createSerializableImageThumbnail(file, 600, 0.75);

    const imageObj = {
      imageId: `IMG-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      file,
      fileName: file.name,
      fileSize: file.size,
      imageType: imageType || nextImageType,
      preview,
      previewDataUrl: previewDataUrl || preview,
      url: preview,
      quality,
      qualityScore: quality.score,
      qualityStatus: quality.quality,
      createdAt: new Date().toISOString(),
      isDemoPreset: false,
    };

    const nextList = [...labelImages, imageObj];
    setLabelImages(nextList);
    setQualityWarnings(collectImageQualityWarnings(nextList));
    toast.success(`Captured ${imageObj.imageType} — starting instant scan!`);
    await handleAnalyze(nextList);
  };

  const handleSelectPreset = (sample) => {
    if (!demoAuthEnabled) return;
    revokeAllTrackedBlobUrls();
    const dummyFile = new File(['sample content'], sample.file, { type: 'image/png' });
    if (sample.category) {
      setSelectedCategory(sample.category);
    }
    setLabelImages([]);
    setQualityWarnings([]);
    handleAddImage(dummyFile, 'Front Label', true);
    if (sample.id === 'sample-conflict') {
      // Add secondary back label for conflict simulation
      const backFile = new File(['sample back content'], 'conflict_back_label.png', { type: 'image/png' });
      handleAddImage(backFile, 'Back Label', true);
    }
    toast.success(`Loaded sample: ${sample.label}`);
  };

  const handleRemoveImage = (idOrIdx) => {
    const target = labelImages.find((img, idx) => img.imageId === idOrIdx || idx === idOrIdx);
    if (target?.preview) {
      revokeTrackedBlobUrl(target.preview);
    }
    if (target?.imageId) {
      releaseManagedImage(target.imageId);
      for (const k of ocrExtractCacheRef.current.keys()) {
        if (k.startsWith(`${target.imageId}:`)) ocrExtractCacheRef.current.delete(k);
      }
    }
    const nextImages = labelImages.filter((img, idx) => img.imageId !== idOrIdx && idx !== idOrIdx);
    setLabelImages(nextImages);
    setQualityWarnings(collectImageQualityWarnings(nextImages));
    if (nextImages.length === 0) {
      setPythonBackendError(null);
      setComplianceSubmitError(null);
      setUnreadableGuidance(null);
      setFusionResult(null);
    }
    toast.success('Label image removed');
  };

  const handleRotateImage = async (idOrIdx) => {
    const targetIdx = labelImages.findIndex((img, idx) => img.imageId === idOrIdx || idx === idOrIdx);
    if (targetIdx === -1) return;
    const target = labelImages[targetIdx];
    if (target.isDemoPreset || !target.file) return;

    try {
      const rotated = await rotateImageFile(target.file, 90);
      if (!rotated) return;
      if (rotated.preview && rotated.preview.startsWith('blob:')) {
        createdBlobUrlsRef.current.add(rotated.preview);
      }
      if (target.preview) {
        revokeTrackedBlobUrl(target.preview);
      }
      if (target.imageId) {
        for (const k of ocrExtractCacheRef.current.keys()) {
          if (k.startsWith(`${target.imageId}:`)) ocrExtractCacheRef.current.delete(k);
        }
      }
      setLabelImages(prev =>
        prev.map((item, idx) =>
          idx === targetIdx
            ? { ...item, file: rotated.file, preview: rotated.preview, url: rotated.preview }
            : item
        )
      );
      toast.success(`Rotated ${target.imageType} 90°`);
    } catch {
      toast.error('Could not rotate image');
    }
  };

  const handleClear = () => {
    cancelActiveScan();
    revokeAllTrackedBlobUrls();
    releaseAllManagedImages();
    clearActiveScanSession();
    setLabelImages([]);
    ocrExtractCacheRef.current.clear();
    setEditedData({});
    setSelectedCategory('GENERAL_PACKAGED');
    setMatchedProducts([]);
    setSelectedProductId(null);
    setIsCreatingNewProduct(false);
    setAnalysisProgress(null);
    setFusionResult(null);
    setQualityWarnings([]);
    setUnreadableGuidance(null);
    setBarcodeResults([]);
    setIsAnalyzing(false);
    setCombinedRawText('');
    setPythonBackendError(null);
    setPreprocessReport([]);
    reset();
  };

  const handleAnalyze = async (overrideImages = null) => {
    if (isAnalyzing) return;
    const imagesToProcess = (Array.isArray(overrideImages) && overrideImages.length > 0)
      ? overrideImages
      : labelImages;

    if (imagesToProcess.length === 0) {
      toast.error('Please upload or capture at least one product label image.');
      return;
    }

    // Abort any prior in-flight scan and claim a new monotonic scan ID
    cancelActiveScan();
    const scanId = ++activeScanIdRef.current;
    const controller = new AbortController();
    activeAbortRef.current = controller;

    const isScanCurrent = () =>
      isMountedRef.current &&
      activeScanIdRef.current === scanId &&
      !controller.signal.aborted;

    setQualityWarnings(collectImageQualityWarnings(imagesToProcess));
    setUnreadableGuidance(null);
    setBarcodeResults([]);
    setPythonBackendError(null);
    setPreprocessReport([]);
    setIsAnalyzing(true);
    setCombinedRawText('');

    try {
      const usePythonPipeline =
        preprocessMode === 'python_opencv' &&
        !imagesToProcess.some((img) => img.isDemoPreset);

      let fused = null;
      let joinedRawText = '';
      let collectedPreprocessMeta = [];

      setAnalysisProgress({ stepIndex: 0, stepName: PROCESS_STEPS[0] });
      setAnalysisProgress({ stepIndex: 1, stepName: PROCESS_STEPS[1] });

      if (usePythonPipeline) {
        try {
          setAnalysisProgress({ stepIndex: 2, stepName: PROCESS_STEPS[2] });
          const pyRes = await runPythonOcrPipeline(imagesToProcess, {
            scanId: `SCAN-UI-${scanId}`,
            ocrCache: ocrExtractCacheRef.current,
            concurrency: 2,
            signal: controller.signal,
            onStage: (stageName) => {
              if (!isScanCurrent()) return;
              if (stageName === 'ocr_extraction') {
                setAnalysisProgress({ stepIndex: 3, stepName: PROCESS_STEPS[3] });
              } else if (stageName === 'declaration_detection') {
                setAnalysisProgress({ stepIndex: 4, stepName: PROCESS_STEPS[4] });
              } else if (stageName === 'data_fusion') {
                setAnalysisProgress({ stepIndex: 6, stepName: PROCESS_STEPS[6] });
              }
            },
          });
          if (!isScanCurrent()) return;

          fused = pyRes.fusionResult;
          joinedRawText = pyRes.combinedRawText;
          collectedPreprocessMeta = pyRes.preprocessReport;

          setAnalysisProgress({ stepIndex: 5, stepName: PROCESS_STEPS[5] });
          const barcodeResultsList = await Promise.all(
            imagesToProcess.map((img) => detectBarcodes(img.file, img.imageId, { isDemoPreset: img.isDemoPreset }))
          );
          if (!isScanCurrent()) return;
          setBarcodeResults(barcodeResultsList);
        } catch (pyErr) {
          if (pyErr?.name === 'AbortError' || !isScanCurrent()) return;
          const errMsg = pyErr?.message || 'Python OCR + OpenCV pipeline backend is unavailable.';
          setPythonBackendError(errMsg);
          toast.error(errMsg, { duration: 6000 });
          return;
        }
      } else {
        const multiScanData = [];
        const rawTextSegments = [];

        for (const img of imagesToProcess) {
          if (!isScanCurrent()) return;
          setAnalysisProgress({ stepIndex: 2, stepName: PROCESS_STEPS[2] });

          const ocrInputFile = img.file;
          collectedPreprocessMeta.push({
            imageId: img.imageId,
            imageType: img.imageType,
            fileName: img.fileName,
            engine: img.isDemoPreset ? 'demo_preset' : 'browser_js',
          });

          const imgMeta = {
            imageId: img.imageId,
            imageType: img.imageType,
            fileName: img.fileName,
            signal: controller.signal,
            onStage: (stageName) => {
              if (!isScanCurrent()) return;
              if (stageName === 'preprocessing') {
                setAnalysisProgress({ stepIndex: 2, stepName: PROCESS_STEPS[2] });
              } else if (stageName === 'ocr_extraction') {
                setAnalysisProgress({ stepIndex: 3, stepName: PROCESS_STEPS[3] });
              } else if (stageName === 'declaration_detection') {
                setAnalysisProgress({ stepIndex: 4, stepName: PROCESS_STEPS[4] });
              }
            },
          };

          const isBlurry = img.quality?.metrics?.blurScore < 70 ||
            img.quality?.metrics?.laplacianVariance < 90 ||
            (Array.isArray(img.quality?.flags) && img.quality.flags.some(f => typeof f === 'string' && f.toLowerCase().includes('blur')));

          let res = await startScan(ocrInputFile, img.isDemoPreset || false, imgMeta);
          if (!isScanCurrent()) return;

          if (shouldRunSharpenRetry({ ocrResult: res, isBlurry, isDemoPreset: img.isDemoPreset })) {
            try {
              const sharpenedPrep = await preprocessImage(ocrInputFile, {
                grayscale: true,
                contrastEnhance: true,
                sharpen: true,
                sharpenStrength: 0.85,
              });

              try {
                if (!isScanCurrent()) return;
                if (sharpenedPrep?.processedBlob) {
                  const retryRes = await startScan(sharpenedPrep.processedBlob, false, imgMeta);
                  if (!isScanCurrent()) return;
                  if (retryRes?.success) {
                    res = evaluateOcrSharpenRetry(res, retryRes);
                  }
                }
              } finally {
                if (sharpenedPrep?.processedImage) {
                  revokeTrackedBlobUrl(sharpenedPrep.processedImage);
                }
              }
            } catch (retryErr) {
              if (retryErr?.name === 'AbortError' || !isScanCurrent()) return;
              console.warn('Sharpened OCR retry pass skipped:', retryErr);
            }
          }

          if (res?.rawText && res.rawText.trim()) {
            const rotNote = res.appliedRotation ? ` (Auto-rotated ${res.appliedRotation}°)` : '';
            rawTextSegments.push(`[${img.imageType} — ${img.fileName}${rotNote}]\n${res.rawText.trim()}`);
          }

          setAnalysisProgress({ stepIndex: 5, stepName: PROCESS_STEPS[5] });
          const bc = await detectBarcodes(img.file, img.imageId, { isDemoPreset: img.isDemoPreset });
          if (!isScanCurrent()) return;
          setBarcodeResults(prev => [...prev, bc]);

          let extracted = res?.extractedData || {};
          if (img.fileName?.includes('conflict_back') && img.isDemoPreset) {
            extracted = {
              ...extracted,
              mrp: { value: '₹125', confidence: 0.95 },
            };
          }

          multiScanData.push({
            imageId: img.imageId,
            imageType: img.imageType,
            extractedData: extracted,
            rawOCRData: res?.rawOCRData,
          });
        }

        if (!isScanCurrent()) return;
        joinedRawText = rawTextSegments.join('\n\n');
        setAnalysisProgress({ stepIndex: 6, stepName: PROCESS_STEPS[6] });
        fused = fuseMultiImageScan(multiScanData);
      }

      if (!isScanCurrent()) return;
      setCombinedRawText(joinedRawText);
      setPreprocessReport(collectedPreprocessMeta);
      setFusionResult(fused);

      const postOcrGuidance = evaluateUnreadableScanGuidance({
        images: imagesToProcess,
        unifiedData: fused?.unifiedData,
      });
      setUnreadableGuidance(postOcrGuidance);
      if (postOcrGuidance?.shouldWarn) {
        toast('Some declarations could not be read due to image blur or poor quality. Please upload a clearer photo or verify manually.', {
          icon: '⚠️',
          duration: 6000,
        });
      }

      if (fused.hasConflicts) {
        const conflictFields = fused.conflicts.map(c => c.fieldLabel).join(', ');
        toast.error(`CONFLICT DETECTED: Conflicting ${conflictFields} found across label images!`, { duration: 5000 });
      }

      const primaryName = fused.unifiedData?.productName?.value || '';

      // Auto-detect commodity category from extracted text when using default category
      if (selectedCategory === 'GENERAL_PACKAGED' && !labelImages.some(img => img.isDemoPreset)) {
        const detectedCat = detectCategoryFromText(joinedRawText, primaryName);
        if (detectedCat?.id) {
          setSelectedCategory(detectedCat.id);
        }
      }

      // Match existing SQLite products if productName extracted
      if (primaryName) {
        try {
          const sqliteProducts = await fetchProductsFromSQLite({ search: primaryName });
          if (!isScanCurrent()) return;
          const matches = scoreProductMatches(
            { productName: primaryName, categoryId: selectedCategory },
            sqliteProducts
          );
          setMatchedProducts(matches);
          if (matches.length > 0) {
            setSelectedProductId(matches[0].product.productId);
          }
        } catch {
          // Non-fatal: new product will be registered on compliance save
        }
      }
    } finally {
      if (isMountedRef.current && activeScanIdRef.current === scanId) {
        setIsAnalyzing(false);
        if (activeAbortRef.current === controller) {
          activeAbortRef.current = null;
        }
      }
    }
  };

  const handleFieldEdit = (key, val, verifyExisting = false) => {
    const baseField = fusionResult?.unifiedData?.[key] || ocrResult?.extractedData?.[key] || {};
    const trimmed = val && typeof val === 'string' ? val.trim() : '';
    const hasText = Boolean(trimmed);
    setEditedData(prev => ({
      ...prev,
      [key]: {
        ...baseField,
        originalValue: baseField.originalValue ?? baseField.value ?? null,
        value: val,
        normalizedValue: hasText ? trimmed : null,
        parsedDetails: null,
        canonicalValue: null,
        canonicalUnit: null,
        // Confirming the already extracted text is a human verification,
        // not a new OCR reading. Preserve the actual OCR confidence.
        confidence: hasText ? (verifyExisting ? (baseField.confidence ?? 0) : Math.max(baseField.confidence || 0.85, 0.85)) : 0,
        status: hasText ? 'MANUALLY_VERIFIED' : 'NOT_DETECTED',
        isManualEdit: hasText,
        manualOverride: hasText,
        rejectedAsNoise: false,
        rejectionReason: null,
        manualVerificationRequired: !hasText,
      },
    }));
  };

  const handleRunCompliance = async () => {
    if (isSubmittingCompliance) return;
    if (labelImages.some(image => image.isDemoPreset)) {
      toast.error('Demo presets are simulations. Upload real label photos to save an inspection.');
      return;
    }
    setComplianceSubmitError(null);
    setIsSubmittingCompliance(true);
    setAnalysisProgress({ stepIndex: 7, stepName: PROCESS_STEPS[7] });

    try {
      const finalData = {};
      const fused = fusionResult?.unifiedData || ocrResult?.extractedData || {};

      Object.keys(FIELD_LABELS).forEach(key => {
        const candidate = editedData[key] ?? fused[key] ?? { value: null, confidence: 0 };
        const isManual = Boolean(candidate.manualOverride || candidate.isManualEdit);
        finalData[key] = {
          ...candidate,
          originalValue: candidate.originalValue ?? candidate.rawValue ?? candidate.value ?? null,
          normalizedValue: isManual
            ? (candidate.value ?? null)
            : (candidate.normalizedValue ?? candidate.value ?? null),
          isManualEdit: isManual,
          manualOverride: isManual,
        };
      });

      const imageQualityContext = buildImageQualityContext(labelImages);
      const mappedWithEvidence = attachVisualEvidence(finalData, labelImages);

      // Source of truth: Python Compliance Engine (/compliance/evaluate). Never silently fall back to JS.
      const result = await evaluateComplianceWithPython({
        declarations: mappedWithEvidence,
        productCategory: selectedCategory,
        imageQualityContext,
      });

      // Sync final normalized declarations from Python compliance back while keeping visual evidence
      const finalNormalizedDeclarations = {};
      Object.keys(FIELD_LABELS).forEach(key => {
        const evalNorm = result?.normalizedData?.[key];
        const origField = mappedWithEvidence[key] || {};
        finalNormalizedDeclarations[key] = evalNorm
          ? {
              ...origField,
              ...evalNorm,
              evidence: origField.evidence || evalNorm.evidence || null,
              boundingBox: origField.boundingBox || evalNorm.boundingBox || null,
              imageRegion: origField.imageRegion || evalNorm.imageRegion || origField.boundingBox || null,
              sourceImageId: origField.sourceImageId || evalNorm.sourceImageId || null,
              sourceImageType: origField.sourceImageType || evalNorm.sourceImageType || null,
              originalValue: origField.originalValue ?? evalNorm.originalValue ?? null,
              isManualEdit: Boolean(origField.isManualEdit || evalNorm.manualOverride),
              manualOverride: Boolean(origField.manualOverride || evalNorm.manualOverride),
            }
          : origField;
      });

      if (fusionResult?.hasConflicts) {
        result.overallStatus = 'NEEDS_REVIEW';
        result.issues = {
          ...(result.issues || {}),
          review: [
            ...(result.issues?.review || []),
            'CONFLICT DETECTED: Conflicting values extracted across Front & Back labels. Manual Verification Required.',
          ],
        };
      }

      const coverage = calculateEvidenceCoverage(result.checks || result.results);

      // Stable submission IDs prevent duplicate SQLite rows on retry
      if (!pendingSubmissionRef.current) {
        const suffix = `${Date.now().toString(36).toUpperCase()}-${Math.random().toString(36).slice(2, 6).toUpperCase()}`;
        pendingSubmissionRef.current = {
          scanId: `SCAN-${suffix}`,
          assessmentId: `ASM-${suffix}`,
          productId:
            selectedProductId && !isCreatingNewProduct
              ? selectedProductId
              : `PRD-${suffix}`,
        };
      }
      const { scanId, assessmentId, productId } = pendingSubmissionRef.current;

      const productPayload = {
        productId,
        productName: finalNormalizedDeclarations.productName?.normalizedValue || finalNormalizedDeclarations.productName?.value || 'New Packaged Commodity',
        name: finalNormalizedDeclarations.productName?.normalizedValue || finalNormalizedDeclarations.productName?.value || 'New Packaged Commodity',
        category: selectedCategory,
        categoryId: selectedCategory,
        manufacturer: finalNormalizedDeclarations.manufacturer?.normalizedValue || finalNormalizedDeclarations.manufacturer?.value || 'Unknown Manufacturer',
        brand: finalNormalizedDeclarations.brand?.normalizedValue || finalNormalizedDeclarations.brand?.value || null,
      };

      const scanPayload = {
        scanId,
        productId,
        category: selectedCategory,
        scannedBy: user?.name || 'Inspector',
        scannedById: user?.id || user?.uid || null,
        rawOcrText: combinedRawText || ocrResult?.rawText || '',
        rawOcrData: { text: combinedRawText || ocrResult?.rawText || 'Multi-Image Fusion OCR' },
        normalizedData: finalNormalizedDeclarations,
      };

      const assessmentPayload = {
        ...result,
        assessmentId,
        scanId,
        productId,
        summary: {
          ...(result.summary || {}),
          complianceScore: result.complianceScore,
          evidenceCoverage: coverage.coveragePercentage,
        },
      };

      const saved = await persistInspectionToSQLite({
        scan: scanPayload,
        product: productPayload,
        images: labelImages,
        declarations: finalNormalizedDeclarations,
        assessment: assessmentPayload,
        imageQualityContext,
        actor: {
          userId: user?.id || user?.uid || null,
          userName: user?.name || 'Inspector',
          userRole: user?.role || 'INSPECTOR',
        },
      });

      pendingSubmissionRef.current = null;
      clearActiveScanSession();

      const persistedImages = (saved.images || []).map((img, idx) => ({
        ...(labelImages[idx] || {}),
        imageId: img.imageId,
        logicalImageId: img.logicalImageId,
        imageType: img.imageType,
        url: img.url,
        preview: img.url,
      }));

      toast.success('Compliance evaluation & SQLite persistence complete!');
      if (
        saved?.assessment?.overallStatus === 'NON_COMPLIANT' &&
        getUiPreferences().nonComplianceAlerts
      ) {
        toast.error('Non-Compliance Alert: Mandatory Legal Metrology declaration(s) failed.', {
          duration: 4500,
        });
      }

      navigate(`/result/${saved.assessment.assessmentId}`, {
        state: {
          extractedData: saved.declarations || mappedWithEvidence,
          complianceResult: {
            ...saved.assessment,
            evidenceCoverage: coverage.coveragePercentage,
            fusionResult,
          },
          imageUrl: persistedImages[0]?.url || null,
          categoryId: selectedCategory,
          labelImages: persistedImages,
          product: saved.product,
          scan: saved.scan,
        },
      });
    } catch (err) {
      console.error('Phase 10G compliance/persistence error:', err);
      const message =
        err?.code === 'DUPLICATE_INSPECTION' && err?.details?.existingAssessmentId
          ? `This inspection was already saved (${err.details.existingAssessmentId}).`
          : (err?.message || 'Failed to evaluate compliance or save to SQLite. Please retry.');
      setComplianceSubmitError(message);
      toast.error(message);
    } finally {
      if (isMountedRef.current) {
        setIsSubmittingCompliance(false);
      }
    }
  };

  const activeFusedData = fusionResult?.unifiedData || ocrResult?.extractedData || {};
  const hasGenuineDeclarations = Object.entries(activeFusedData).some(([k, v]) =>
    ['productName', 'mrp', 'netQuantity', 'manufacturer'].includes(k) &&
    v?.value &&
    v?.confidence >= 0.70 &&
    v?.status !== 'NOT_DETECTED'
  );

  return (
    <div className="max-w-4xl animate-fade-in space-y-6">
      {/* Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Advanced Visual Product Inspection</h1>
          <p className="page-desc">Upload multiple label images (Front, Back, Side) for OCR extraction, visual evidence mapping & conflict detection.</p>
        </div>
      </div>

      {/* Quick Test Demo Samples */}
      {demoAuthEnabled && stage === 'idle' && labelImages.length === 0 && (
        <div className="bg-[var(--bg-card)] border border-[var(--color-border)] rounded-lg p-4">
          <div className="flex items-center justify-between flex-wrap gap-2 mb-2.5">
            <span className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
              <PlayCircle className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
              Quick Test Demo Scenarios (Phase 5 Visual Evidence):
            </span>
            <span className="text-[11px] text-[var(--text-secondary)]">Click any preset to test demo scenarios</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {DEMO_SAMPLES.map(sample => (
              <button
                key={sample.id}
                onClick={() => handleSelectPreset(sample)}
                className={`text-xs px-3 py-1.5 rounded-lg border font-medium transition-all hover:scale-[1.02] ${sample.bg}`}
              >
                + {sample.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Upload & Multi-Image Section */}
      {(stage === 'idle' || stage === 'processing' || isAnalyzing) && (
        <div className="card space-y-5">
          {/* Input Method Toggle Tabs */}
          <div className="flex items-center justify-between border-b border-[var(--color-border)] pb-3 flex-wrap gap-3">
            <div className="flex items-center gap-2">
              <button
                type="button"
                id="tab-upload-images"
                onClick={() => setActiveTab('upload')}
                className={`flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-bold transition-colors ${
                  activeTab === 'upload'
                    ? 'bg-[#0F766E] text-white shadow-sm'
                    : 'bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-[var(--color-border)]'
                }`}
              >
                <Upload className="w-4 h-4" />
                Upload Images
              </button>

              <button
                type="button"
                id="tab-camera-scanner"
                onClick={() => setActiveTab('camera')}
                className={`flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-bold transition-colors ${
                  activeTab === 'camera'
                    ? 'bg-[#0F766E] text-white shadow-sm'
                    : 'bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-[var(--color-border)]'
                }`}
              >
                <Camera className="w-4 h-4" />
                <span>Live Camera Scanner</span>
                <span className="text-[10px] tracking-wider px-1.5 py-0.5 rounded bg-[var(--bg-secondary)] text-[var(--text-secondary)] border border-[var(--color-border)] font-bold uppercase">
                  Counter Scan
                </span>
              </button>
            </div>

            <div className="flex items-center gap-3 flex-wrap">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-[var(--text-secondary)]">Preprocessing:</span>
                <select
                  id="preprocess-mode-select"
                  value={preprocessMode}
                  onChange={e => {
                    setPreprocessMode(e.target.value);
                    setPythonBackendError(null);
                  }}
                  className="form-input text-xs font-semibold text-[var(--text-primary)] py-1.5 px-2.5 bg-[var(--bg-main)] border-[var(--color-border)]"
                >
                  <option value="python_opencv">Python OCR + OpenCV Pipeline</option>
                  <option value="browser_js">Browser Canvas (JS)</option>
                </select>
              </div>

              {activeTab === 'upload' && (
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-[var(--text-secondary)]">Label Type:</span>
                  <select
                    value={nextImageType}
                    onChange={e => setNextImageType(e.target.value)}
                    className="form-input text-xs font-semibold text-[var(--text-primary)] py-1.5 px-2.5 bg-[var(--bg-main)] border-[var(--color-border)]"
                  >
                    {LABEL_TYPES.map(type => (
                      <option key={type} value={type}>{type}</option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          </div>

          {activeTab === 'upload' ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <UploadBox
                onFileSelect={(file) => handleAddImage(file, nextImageType, false)}
                error={error}
              />

              {/* Uploaded Gallery */}
              <ImageGallery
                images={labelImages}
                onRemove={handleRemoveImage}
                onRotate={handleRotateImage}
              />
            </div>
          ) : (
            <div className="space-y-4">
              <LiveCameraScanner
                initialLabelType={nextImageType}
                onCapture={(file, type, instant) => {
                  if (!instant) {
                    handleAddImage(file, type, false);
                  }
                }}
                onInstantScan={handleInstantScanFromCamera}
                onClose={() => setActiveTab('upload')}
                autoScanAvailable={!isAnalyzing && stage !== 'processing'}
              />

              {/* Uploaded Gallery below camera */}
              {labelImages.length > 0 && (
                <div className="pt-2">
                  <h3 className="text-xs font-bold text-[var(--text-primary)] mb-2">Captured / Uploaded Labels ({labelImages.length}):</h3>
                  <ImageGallery
                    images={labelImages}
                    onRemove={handleRemoveImage}
                    onRotate={handleRotateImage}
                  />
                </div>
              )}
            </div>
          )}

          {/* Python + OpenCV Backend Error Banner */}
          {pythonBackendError && (
            <div id="python-backend-error" className="p-3.5 bg-red-50 dark:bg-red-950/50 border border-red-200 dark:border-red-800/60 rounded-lg text-xs text-[var(--text-primary)] flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 text-red-700 dark:text-red-300 flex-shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-bold text-red-700 dark:text-red-300">Python OCR + OpenCV Pipeline Error</div>
                <p className="text-[11px] text-[var(--text-primary)]">{pythonBackendError}</p>
              </div>
            </div>
          )}

          {/* Quality Warning Notifications */}
          {qualityWarnings.length > 0 && (
            <div className="p-3 bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/60 rounded-lg text-xs text-[var(--text-primary)] space-y-1">
              <div className="font-bold flex items-center gap-1.5 text-amber-700 dark:text-amber-300">
                <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                Image Quality Notice
              </div>
              {qualityWarnings.map((w, i) => (
                <div key={i} className="text-[11px] text-[var(--text-secondary)]">{w}</div>
              ))}
            </div>
          )}

          {labelImages.length > 0 && stage !== 'processing' && !isAnalyzing && (
            <div className="pt-3 border-t border-[var(--color-border)] flex justify-end">
              <Button
                id="analyze-product-btn"
                variant="primary"
                size="lg"
                icon={PlayCircle}
                onClick={handleAnalyze}
                loading={processing || isAnalyzing}
                className="shadow-sm"
              >
                Start Visual Inspection Analysis ({labelImages.length} Label Images)
              </Button>
            </div>
          )}

          {/* Processing 8-Step Progress */}
          {(stage === 'processing' || isAnalyzing) && analysisProgress && (
            <div className="p-4 bg-[var(--bg-secondary)] rounded-lg border border-[var(--color-border)]">
              <h3 className="text-sm font-semibold text-[var(--text-primary)] mb-4">Running Visual Inspection Analysis…</h3>
              <ProgressStepper
                steps={PROCESS_STEPS}
                currentStep={analysisProgress.stepIndex}
              />
            </div>
          )}
        </div>
      )}

      {/* Inspection Results Review & Conflict Warning */}
      {!isAnalyzing && (stage === 'review' || stage === 'done' || Boolean(fusionResult)) && (fusionResult || ocrResult) && (
        <div className="space-y-4">
          {/* CONFLICT DETECTED ALERT BANNER */}
          {fusionResult?.hasConflicts && (
            <div className="card bg-red-50 dark:bg-red-950/50 border border-red-200 dark:border-red-800/60 p-4">
              <div className="flex items-start gap-3">
                <ShieldAlert className="w-6 h-6 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
                <div>
                  <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2 flex-wrap">
                    CONFLICT DETECTED ACROSS LABEL IMAGES
                    <span className="text-[11px] bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300 border border-red-200 dark:border-red-800/60 font-semibold px-2 py-0.5 rounded">
                      Manual Verification Required
                    </span>
                  </h3>
                  <p className="text-xs text-[var(--text-secondary)] mt-1">
                    Different values were extracted for statutory declarations across label images. This assessment will be set to <strong className="text-[var(--text-primary)]">NEEDS REVIEW</strong>.
                  </p>
                  <div className="mt-2 text-xs font-mono bg-[var(--bg-main)] p-2.5 rounded border border-red-200 dark:border-red-800/60 space-y-1">
                    {fusionResult.conflicts.map((c, i) => (
                      <div key={i} className="text-red-700 dark:text-red-300 font-bold">
                        • {c.fieldLabel}: {c.occurrences.map(o => `${o.imageLabel}: ${o.value}`).join(' vs ')}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* NO GENUINE PRODUCT DETECTED ALERT BANNER */}
          {!hasGenuineDeclarations && !labelImages.some(img => img.isDemoPreset) && (
            <div className="card bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/60 p-4 shadow-sm">
              <div className="flex items-start gap-3">
                <AlertTriangle className="w-6 h-6 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                <div className="flex-1">
                  <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
                    No Genuine Packaged Commodity Declarations Detected
                  </h3>
                  <p className="text-xs text-[var(--text-secondary)] mt-1">
                    {activeTab === 'camera'
                      ? 'The camera snapshot does not appear to contain a readable packaged product or statutory declarations (such as MRP, Net Quantity, Brand Name, or Manufacturer).'
                      : 'The uploaded label image does not appear to contain a readable packaged product or statutory declarations (such as MRP, Net Quantity, Brand Name, or Manufacturer).'}
                  </p>
                  <p className="text-xs text-[var(--text-primary)] mt-1.5 font-semibold">
                    👉 <strong>Action Required:</strong> {activeTab === 'camera'
                      ? 'Point the camera directly at a real product packet with clear lighting, or enter the values manually below.'
                      : 'Upload a clearer product label photograph with good lighting, or enter the values manually below.'}
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* EXISTING PRODUCT DETECTION PROMPT */}
          {matchedProducts.length > 0 && (
            <div className="card bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/60 p-4">
              <div className="flex items-start gap-3">
                <PackageCheck className="w-6 h-6 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                <div className="flex-1">
                  <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
                    Existing product detected in master catalog
                  </h3>
                  <div className="mt-2 space-y-2">
                    {matchedProducts.map(({ product }) => (
                      <div key={product.productId} className="p-3 bg-[var(--bg-secondary)] rounded-lg border border-[var(--color-border)] text-xs flex justify-between items-center">
                        <div>
                          <div className="font-bold text-[var(--text-primary)]">{product.productName}</div>
                          <div className="text-[11px] text-[var(--text-secondary)]">Mfr: {product.manufacturer}</div>
                        </div>
                        <button
                          onClick={() => setSelectedProductId(product.productId)}
                          className="px-3 py-1.5 bg-[#0F766E] hover:bg-[#0D665F] text-white rounded text-xs font-semibold transition-colors"
                        >
                          Use Existing Product
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

            {/* Extracted Declaration Table */}
          <div className="card">
            <div className="flex items-start justify-between mb-4 flex-wrap gap-3">
              <div>
                <h2 className="section-title text-base">Fused Product Declaration Data</h2>
                <p className="section-subtitle">Multi-image unified declaration extracted values and visual evidence mapping.</p>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <div className="flex items-center gap-1.5">
                  <label htmlFor="scan-category-select" className="text-xs font-semibold text-[var(--text-secondary)]">
                    Category:
                  </label>
                  <select
                    id="scan-category-select"
                    value={selectedCategory}
                    onChange={(e) => setSelectedCategory(e.target.value)}
                    className="form-input text-xs font-semibold text-[var(--text-primary)] py-1.5 px-2.5 bg-[var(--bg-main)] border-[var(--color-border)]"
                  >
                    {PRODUCT_CATEGORIES.map((cat) => (
                      <option key={cat.id} value={cat.id}>
                        {cat.name}
                      </option>
                    ))}
                  </select>
                </div>
                <Button variant="secondary" size="sm" icon={Camera} onClick={handleClear}>
                  Scan New Commodity
                </Button>
              </div>
            </div>

            {preprocessReport.length > 0 && (
              <div id="preprocess-report-banner" className="mb-4 p-3 bg-[var(--bg-secondary)] border border-[var(--color-border)] rounded-lg text-xs space-y-1">
                <div className="font-semibold text-[var(--text-primary)]">
                  Preprocessing Engine:{' '}
                  <span className="text-[#0F766E] dark:text-[#2DD4BF]">
                    {preprocessReport[0]?.engine === 'python-opencv'
                      ? `Python + OpenCV ${preprocessReport[0]?.opencvVersion || ''}`
                      : preprocessReport[0]?.engine === 'demo_preset'
                        ? 'Demo Preset'
                        : 'Browser Canvas (JS)'}
                  </span>
                </div>
                {preprocessReport.some(r => r.engine === 'python-opencv') && (
                  <div className="text-[11px] text-[var(--text-secondary)] font-mono space-y-0.5">
                    {preprocessReport.filter(r => r.engine === 'python-opencv').map((r) => (
                      <div key={r.imageId}>
                        {r.imageType}: {r.originalWidth}x{r.originalHeight} → {r.processedWidth}x{r.processedHeight} · {r.pipeline?.join(', ')} ({r.processingTimeMs} ms)
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {unreadableGuidance?.shouldWarn && (
              <div className="mb-4 p-3.5 bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/60 rounded-lg text-xs text-[var(--text-primary)] flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <div className="font-bold text-amber-700 dark:text-amber-300">Unreadable or Low-Confidence Declarations Detected</div>
                  <p className="text-[11px] leading-relaxed text-[var(--text-secondary)]">{unreadableGuidance.message}</p>
                </div>
              </div>
            )}

            <div className="divide-y divide-[var(--color-border)]">
              {Object.entries(FIELD_LABELS).map(([key, label]) => {
                const fieldVal = fusionResult?.unifiedData?.[key] || ocrResult?.extractedData?.[key];
                const editedVal = editedData[key];
                const {
                  displayVal,
                  conf,
                  confidenceColor,
                  isConflict,
                  verificationStatus,
                  needsManualReview,
                  remarks,
                } = resolveDeclarationDisplayState(fieldVal, editedVal);
                const sourceBadge = fieldVal?.sourceImageType || fieldVal?.imageType || null;
                const onlinePrice = fieldVal?.onlineSellingPrice || null;
                const inputPlaceholder = displayVal
                  ? ''
                  : onlinePrice
                    ? `Online app price ${onlinePrice} — enter printed MRP if shown`
                    : 'Not detected — enter manually';

                return (
                  <div key={key} className={`py-3 grid grid-cols-1 sm:grid-cols-5 gap-2 sm:gap-4 items-center ${isConflict ? 'bg-red-50 dark:bg-red-950/50 p-2 rounded' : ''}`}>
                    <div className="sm:col-span-1">
                      <span className="text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider">{label}</span>
                      {sourceBadge && (
                        <div className="text-[10px] text-[var(--text-secondary)] font-medium">
                          Source: {sourceBadge}
                        </div>
                      )}
                    </div>
                    <div className="sm:col-span-2">
                      <input
                        type="text"
                        className={`form-input text-sm ${isConflict ? 'border-red-500 dark:border-red-600 bg-red-50 dark:bg-red-950/50 text-[var(--text-primary)] font-bold' : ''} ${!displayVal ? 'border-red-200 dark:border-red-800/60 bg-red-50 dark:bg-red-950/50 text-[var(--text-primary)]' : ''}`}
                        value={displayVal}
                        placeholder={inputPlaceholder}
                        onChange={e => handleFieldEdit(key, e.target.value)}
                      />
                      {(!displayVal || verificationStatus === 'NOT_DETECTED') && (
                        <div className="text-[10px] text-red-700 dark:text-red-300 font-medium mt-0.5">
                          {remarks}
                        </div>
                      )}
                      {displayVal && needsManualReview && (
                        <div className="text-[10px] text-amber-700 dark:text-amber-300 font-medium mt-0.5">
                          {remarks}
                        </div>
                      )}
                      {displayVal && conf > 0 && !isConflict && !fieldVal?.rejectedAsNoise &&
                        verificationStatus !== 'MANUALLY_VERIFIED' &&
                        (conf < 0.75 || fieldVal?.manualVerificationRequired) && (
                          <button
                            type="button"
                            className="mt-1 text-xs font-semibold text-[#0F766E] dark:text-[#2DD4BF] hover:underline"
                            onClick={() => handleFieldEdit(key, displayVal, true)}
                            title="Confirm that this exact value matches the physical label"
                          >
                            Verify shown value
                          </button>
                        )}
                      {displayVal && onlinePrice && (
                        <div className="text-[10px] text-[var(--text-secondary)] font-medium mt-0.5">
                          Package MRP: {displayVal} · Online App Price: {onlinePrice}
                        </div>
                      )}
                      {isConflict && (
                        <div className="text-[10px] text-red-700 dark:text-red-300 font-semibold mt-0.5">
                          Conflict Detected ({fieldVal.conflictingValues?.join(' vs ')})
                        </div>
                      )}
                    </div>
                    <div className="sm:col-span-1">
                      {conf > 0 ? (
                        <ConfidenceBar confidence={conf} color={confidenceColor} />
                      ) : (
                        <span className="text-xs text-red-700 dark:text-red-300 font-semibold">NOT_DETECTED (0%)</span>
                      )}
                    </div>
                    <div className="sm:col-span-1">
                      {isConflict ? (
                        <span className="text-xs text-red-700 dark:text-red-300 font-bold flex items-center gap-1">
                          <AlertTriangle className="w-3 h-3" /> Conflict
                        </span>
                      ) : verificationStatus === 'REJECTED_NOISE' ? (
                        <span className="text-xs text-red-700 dark:text-red-300 font-bold flex items-center gap-1">
                          <AlertCircle className="w-3 h-3" />
                          Rejected Noise
                        </span>
                      ) : verificationStatus === 'NOT_DETECTED' ? (
                        <span className="text-xs text-red-700 dark:text-red-300 font-bold flex items-center gap-1">
                          <AlertCircle className="w-3 h-3" />
                          Not Detected{conf > 0 ? ` (${Math.round(conf * 100)}%)` : ''}
                        </span>
                      ) : verificationStatus === 'MANUALLY_VERIFIED' ? (
                        <span className="text-xs text-emerald-700 dark:text-emerald-300 font-semibold flex items-center gap-1">
                          <CheckCircle className="w-3 h-3" /> Manually Verified
                        </span>
                      ) : verificationStatus === 'NEEDS_REVIEW' ? (
                        <span className="text-xs text-amber-700 dark:text-amber-300 font-bold flex items-center gap-1">
                          <AlertCircle className="w-3 h-3" /> Needs Review ({Math.round(conf * 100)}%)
                        </span>
                      ) : (
                        <span className="text-xs text-emerald-700 dark:text-emerald-300 font-semibold flex items-center gap-1">
                          <CheckCircle className="w-3 h-3" /> Detected ({Math.round(conf * 100)}%)
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Collapsible Raw OCR Transcript for Audit & Verification */}
            {(combinedRawText || ocrResult?.rawText) && (
              <details className="mt-4 pt-3 border-t border-[var(--color-border)] group">
                <summary className="text-xs font-semibold text-[var(--text-secondary)] cursor-pointer hover:text-[var(--text-primary)] select-none flex items-center gap-1.5">
                  <Info className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
                  View Raw OCR Transcript (Auditing & Verification)
                </summary>
                <div className="mt-2 p-3 bg-[var(--bg-main)] border border-[var(--color-border)] rounded-lg text-xs font-mono text-[var(--text-primary)] whitespace-pre-wrap max-h-48 overflow-y-auto">
                  {combinedRawText || ocrResult?.rawText}
                </div>
              </details>
            )}

            {complianceSubmitError && (
              <div
                id="compliance-submit-error"
                className="mt-4 p-3 rounded-lg border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/40 text-xs text-red-800 dark:text-red-200 flex items-start justify-between gap-3"
              >
                <div className="flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
                  <div>
                    <p className="font-semibold">Python Compliance / SQLite Persistence Error</p>
                    <p className="mt-0.5">{complianceSubmitError}</p>
                  </div>
                </div>
                <Button variant="secondary" size="sm" onClick={handleRunCompliance} disabled={isSubmittingCompliance}>
                  Retry
                </Button>
              </div>
            )}

            <div className="mt-5 pt-4 border-t border-[var(--color-border)] flex gap-3 justify-end">
              <Button variant="secondary" onClick={handleClear} disabled={isSubmittingCompliance}>Cancel</Button>
              <Button
                id="run-compliance-btn"
                variant="primary"
                size="lg"
                icon={ArrowRight}
                iconRight
                disabled={isSubmittingCompliance}
                onClick={handleRunCompliance}
              >
                {isSubmittingCompliance ? 'Evaluating & Saving...' : 'Confirm & Evaluate Compliance'}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
