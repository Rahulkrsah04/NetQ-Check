import { useState, useRef } from 'react';
import { processImage } from '../services/ocrService';
import { runComplianceCheck } from '../services/complianceEngine';

/**
 * useOCR — hook for the full scan pipeline:
 * upload → OCR → normalization → compliance check
 */
export function useOCR() {
  const [processing, setProcessing] = useState(false);
  const [progress, setProgress] = useState(null);
  const [ocrResult, setOcrResult] = useState(null);
  const [complianceResult, setComplianceResult] = useState(null);
  const [error, setError] = useState(null);
  const [stage, setStage] = useState('idle'); // idle | processing | review | compliance | done
  const activeRequestIdRef = useRef(0);

  const startScan = async (imageFile, isDemoPreset = false, imageMeta = null) => {
    const requestId = ++activeRequestIdRef.current;
    const signal = imageMeta?.signal || null;

    setProcessing(true);
    setError(null);
    setOcrResult(null);
    setComplianceResult(null);
    setStage('processing');

    try {
      const result = await processImage(
        imageFile,
        (prog) => {
          if (activeRequestIdRef.current === requestId && !signal?.aborted) {
            setProgress(prog);
          }
        },
        isDemoPreset,
        imageMeta
      );

      // Discard stale or cancelled results without overwriting newer hook state
      if (activeRequestIdRef.current !== requestId || signal?.aborted) {
        return null;
      }

      if (!result.success) {
        throw new Error(result.error || 'Failed to extract text from image');
      }

      setOcrResult(result);
      setStage('review');
      return result;
    } catch (err) {
      if (err?.name === 'AbortError' || signal?.aborted || activeRequestIdRef.current !== requestId) {
        if (activeRequestIdRef.current === requestId) {
          setStage('idle');
        }
        return null;
      }

      setError(
        err.message?.includes('Failed to extract')
          ? "We couldn't read enough information from this image. Please upload a clearer label image."
          : err.message || 'An unexpected error occurred during image processing.'
      );
      setStage('idle');
      return null;
    } finally {
      if (activeRequestIdRef.current === requestId) {
        setProcessing(false);
      }
    }
  };

  const runCompliance = (editedData, categoryId = 'GENERAL_PACKAGED', options = {}) => {
    setStage('compliance');
    const dataToCheck = editedData || ocrResult?.extractedData || {};
    const assessment = runComplianceCheck({
      extractedData: dataToCheck,
      productCategory: categoryId,
      scanId: options.scanId || 'SCAN-' + Date.now(),
      userId: options.userId || 'INSPECTOR-01',
      imageQualityContext: options.imageQualityContext || null,
    });
    setComplianceResult(assessment);
    setStage('done');
    return assessment;
  };

  const reset = () => {
    activeRequestIdRef.current++;
    setProcessing(false);
    setProgress(null);
    setOcrResult(null);
    setComplianceResult(null);
    setError(null);
    setStage('idle');
  };

  return {
    processing,
    progress,
    ocrResult,
    complianceResult,
    error,
    stage,
    startScan,
    runCompliance,
    reset,
  };
}
