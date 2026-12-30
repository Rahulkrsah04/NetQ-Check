// ============================================================
// NetQ Check — Real Image OCR & Declaration Parser
// Advanced, context-aware parser for real product labels and Blinkit screenshots
// Safe OCR corrections, strict MRP physical packaging attribution,
// multi-image evidence tracking, and zero demo fallbacks.
// ============================================================

/**
 * Filter out numbers that represent statutory IDs, barcodes, PIN codes,
 * phone numbers, dates, or FSSAI licenses rather than prices or quantities.
 */
function isNonPriceIdentifier(numStr, contextLine = '') {
  const cleanDigits = numStr.replace(/\D/g, '');
  
  // 1. PIN Codes (exactly 6 digits, often following state / pin / postal code)
  if (/pin|postal|code|bhopal|delhi|mumbai|bangalore|kolkata|chennai|rajkot|\b\d{6}\b/i.test(contextLine) && cleanDigits.length === 6) {
    return true;
  }
  
  // 2. Phone / Helpline numbers (10 digits or 1800 toll free)
  if (/care|helpline|call|phone|tel|mobile|toll\s*free|1800/i.test(contextLine) || (cleanDigits.length === 10 && /^[6-9]/.test(cleanDigits)) || cleanDigits.startsWith('1800')) {
    return true;
  }
  
  // 3. FSSAI License Number (14 digits)
  if (/fssai|lic|license/i.test(contextLine) || cleanDigits.length === 14) {
    return true;
  }
  
  // 4. Barcodes / EAN / UPC (8, 12, 13, 14 digits)
  if (cleanDigits.length >= 8 && cleanDigits.length <= 14 && !numStr.includes('.')) {
    return true;
  }

  // 5. Batch numbers (e.g. B-204, Batch: 104)
  if (/batch|lot|b\.?\s*no/i.test(contextLine)) {
    return true;
  }

  return false;
}

/**
 * Contextual optical correction safety:
 * Only repairs common character confusions when bounded by explicit statutory context.
 * Never performs universal unvalidated string replacements.
 */
export function safeContextualClean(rawText) {
  if (!rawText || typeof rawText !== 'string') return '';

  return rawText
    .replace(/\r\n/g, '\n')
    // Safe context: M.R.P. followed by optional separator and lowercase 'l' before digits
    .replace(/(m\.?r\.?p\.?\s*[:-]?\s*(?:rs\.?|₹|inr)?\s*)l(\d+)/gi, (match, p1, p2) => `${p1}1${p2}`)
    // Safe context: M.R.P. decimal comma confusion like "32,00" (2 trailing digits) -> "32.00"
    .replace(/((?:m\.?\s*r\.?\s*p\.?|m\.?\s*a\.?\s*p\.?|maximum\s*retail\s*price)[^\n]{0,30}?\b\d+),(\d{2})\b/gi, (match, p1, p2) => `${p1}.${p2}`)
    // Safe context: Net Qty / Wt followed by optional separator and 'O' instead of 0
    .replace(/(net\s*(?:qty|quantity|wt|weight|vol|volume)\s*[:-]?\s*)O(\d+)/gi, (match, p1, p2) => `${p1}0${p2}`);
}

// Identity fields need label identity evidence, not merely a familiar food word
// inside a nutrition/allergen chart or the manufacturer's legal name.
const IDENTITY_SECTION_RE = /\b(?:allergen(?:s|\s+information)?|may\s+contain|traces\s+of|ingredients?|nutrition(?:al)?\s+(?:facts|information|values)|protein\s+content|comparative\s+chart|per\s+serv(?:e|ing)|servings?\s+per|also\s+available|consumer\s+care|customer\s+care|manufactured\s+by|marketed\s+by|packed\s+by|factory\s+address|identification\s+of\s+packaging|unit\s+code|lot\s+no|fssai|license\s+no|store\s+in|keep\s+away|directions\s+for\s+use|www\.|pvt\.?\s*\s*ltd\.?|private\s+limited|limited|llp|industries)\b/i;
const IDENTITY_FOOD_RE = /\b(?:dal|egg|eggs|wheat|milk|soy|soya|peanuts?|nuts?|gluten|fish|sesame|rice|sugar|salt)\b/gi;
export function isNonProductIdentityLine(value) {
  const line = String(value || '').trim();
  if (IDENTITY_SECTION_RE.test(line) || /\b(?:get|free|extra|save|offer)\b.*\d+|\d+\s*(?:g|kg|ml|l|%)\s*(?:extra|free|off|protein)\b/i.test(line)) return true;
  if (/@|https?:\/\/|\b\d{5,}\b/.test(line)) return true;
  const foodCount = (line.match(IDENTITY_FOOD_RE) || []).length;
  return foodCount >= 2 && ((line.match(/[,;]/g) || []).length >= 1 || /\b(?:in|contains?|with|traces)\s+(?:dal|eggs?|wheat|milk|soy|peanuts?|nuts?|gluten|fish|sesame)\b/i.test(line));
}

const MANUFACTURER_ADDRESS_RE = /\b(?:\d{3}\s?\d{3}|road|rd\.?|street|plot|sector|floor|block|estate|chambers|industrial|point|marg|nagar|district|dist\.?|village|p\.?o\.?|pin|mumbai|delhi|indore|bengal|pradesh|maharashtra|bangalore|bengaluru|kolkata|chennai|hyderabad|pune|manesar|rajkot|gujarat)\b/i;
function cleanManufacturerLead(value) {
  return String(value || '').replace(/^(?:(?:[\d.]+\s*%?|at|of|in|[a-z])\s*[,;|]\s*)+/i, '').replace(/^[Ee[\]()\d\s|:-]+(?=[A-Z][a-z]{2,})/, '').trim();
}

const VALID_SHORT_BRAND_REGEX = /^[A-Z0-9][A-Z0-9&]{1,3}$/;

/**
 * Field-aware OCR noise check. Protects text fields (`productName`, `brand`,
 * `manufacturer`, `consumerCare`) from symbol/fragment gibberish while preserving
 * legitimate short brands (`3M`, `LG`) and statutory numeric/currency/date/contact values.
 * @param {string} fieldKey
 * @param {string|null|undefined} value
 * @param {number} [confidence=0]
 * @returns {{ isValid: boolean, needsReview: boolean, reason: string|null }}
 */
export function assessDeclarationValueQuality(fieldKey, value, confidence = 0) {
  if (value === null || value === undefined) {
    return { isValid: false, needsReview: false, reason: 'empty' };
  }
  const str = String(value).trim();
  if (!str) {
    return { isValid: false, needsReview: false, reason: 'empty' };
  }

  // Statutory numeric/currency/unit/date fields: validate syntax & flag incomplete/ambiguous fragments
  if (fieldKey === 'mrp') {
    const numMatch = str.match(/(\d+(?:,\d{3})*(?:\.\d{1,2})?)/);
    const amount = numMatch ? parseFloat(numMatch[1].replace(/,/g, '')) : NaN;
    const hasCurrency = /₹|rs\.?|inr/i.test(str);
    if (!numMatch || isNaN(amount) || amount <= 0 || amount >= 100000 || !hasCurrency) {
      return { isValid: false, needsReview: false, reason: 'malformed_or_zero_mrp' };
    }
    const isSingleDigitNoDecimal = amount < 10 && !/\.\d{1,2}/.test(str);
    const needsReview = isSingleDigitNoDecimal || (Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75);
    return { isValid: true, needsReview, reason: isSingleDigitNoDecimal ? 'incomplete_single_digit_mrp' : null };
  }

  if (fieldKey === 'netQuantity') {
    const qtyMatch = str.match(/^(\d+(?:\.\d+)?)\s*(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit)\b/i);
    const amount = qtyMatch ? parseFloat(qtyMatch[1]) : NaN;
    if (!qtyMatch || isNaN(amount) || amount <= 0) {
      return { isValid: false, needsReview: false, reason: 'malformed_or_zero_quantity' };
    }
    const needsReview = Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75;
    return { isValid: true, needsReview, reason: null };
  }

  if (fieldKey === 'manufactureDate' || fieldKey === 'expiryDate') {
    const numericDate = str.match(/^(\d{2})[/.-](\d{2,4})(?:[/.-](\d{2,4}))?$/);
    if (numericDate) {
      const first = parseInt(numericDate[1], 10);
      const second = parseInt(numericDate[2], 10);
      const validTwoPart = !numericDate[3] && first >= 1 && first <= 12;
      const validThreePart = Boolean(numericDate[3]) && first >= 1 && first <= 31 && second >= 1 && second <= 12;
      if (!validTwoPart && !validThreePart) {
        return { isValid: false, needsReview: false, reason: 'invalid_calendar_date' };
      }
    } else if (
      !/^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*[/\-\s]?\s*\d{2,4}$/i.test(str) &&
      !/^\d+\s*(?:months?|days?|years?)/i.test(str)
    ) {
      return { isValid: false, needsReview: false, reason: 'malformed_date_format' };
    }
    return { isValid: true, needsReview: Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75, reason: null };
  }

  if (fieldKey === 'unitSalePrice') {
    const hasRate = /\d+(?:\.\d+)?/.test(str) && parseFloat(str.match(/\d+(?:\.\d+)?/)[0]) > 0;
    const hasCurrency = /₹|rs\.?|inr/i.test(str);
    const hasUnit = /(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l|ltr|unit|pc)/i.test(str);
    if (!hasRate || !hasCurrency || !hasUnit) {
      return { isValid: false, needsReview: false, reason: 'malformed_unit_sale_price' };
    }
    return { isValid: true, needsReview: Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75, reason: null };
  }

  if (fieldKey === 'countryOfOrigin') {
    const needsReview = Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75;
    return { isValid: true, needsReview, reason: null };
  }

  if (fieldKey === 'batchNumber') {
    const hasAlnum = /[a-zA-Z0-9]{2,}/.test(str);
    return {
      isValid: hasAlnum,
      needsReview: hasAlnum && Number(confidence || 0) > 0 && Number(confidence || 0) < 0.75,
      reason: hasAlnum ? null : 'insufficient_batch_content',
    };
  }

  // Consumer care is valid if it contains an email or >= 7-digit phone number
  if (fieldKey === 'consumerCare') {
    const hasEmail = /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/i.test(str);
    const hasPhone = /(?:\d[\s\-().]*){7,}/.test(str);
    if (hasEmail || hasPhone) {
      return { isValid: true, needsReview: Number(confidence || 0) < 0.75, reason: null };
    }
  }

  const nonSpace = str.replace(/\s+/g, '');
  // eslint-disable-next-line no-misleading-character-class -- count Devanagari code points including combining marks for OCR noise screening.
  const alnumCount = (nonSpace.match(/[a-zA-Z0-9\u0900-\u097F]/g) || []).length;
  // eslint-disable-next-line no-misleading-character-class -- count Devanagari code points including combining marks for OCR noise screening.
  const alphaCount = (nonSpace.match(/[a-zA-Z\u0900-\u097F]/g) || []).length;
  const alnumRatio = nonSpace.length > 0 ? alnumCount / nonSpace.length : 0;

  // Reject pure symbols, repeated underscores/dashes, or symbol-dominated OCR artifacts
  if (alnumCount === 0 || alnumRatio < 0.50 || /_{2,}|—{2,}|={2,}|[»«]{1,}/.test(str)) {
    return { isValid: false, needsReview: false, reason: 'symbol_or_artifact_dominated' };
  }

  const tokens = str.split(/\s+/).filter(Boolean);
  // eslint-disable-next-line no-misleading-character-class -- count Devanagari code points including combining marks for OCR noise screening.
  const symbolTokens = tokens.filter((t) => t.replace(/[a-zA-Z0-9\u0900-\u097F]/g, '').length >= t.length);
  if (tokens.length >= 2 && symbolTokens.length / tokens.length >= 0.30) {
    return { isValid: false, needsReview: false, reason: 'excessive_symbol_tokens' };
  }

  if (fieldKey === 'brand') {
    if (isNonProductIdentityLine(str)) return { isValid: false, needsReview: false, reason: 'non_identity_label_text' };
    if (/[:;!?]$/.test(str)) {
      return { isValid: false, needsReview: false, reason: 'trailing_punctuation_fragment' };
    }
    if (VALID_SHORT_BRAND_REGEX.test(str)) {
      return { isValid: true, needsReview: Number(confidence || 0) < 0.75, reason: null };
    }
    if (alphaCount < 3) {
      return { isValid: false, needsReview: false, reason: 'insufficient_alphabetic_content' };
    }
    const needsReview = Number(confidence || 0) < 0.75;
    return { isValid: true, needsReview, reason: null };
  }

  if (fieldKey === 'productName') {
    if (isNonProductIdentityLine(str)) return { isValid: false, needsReview: false, reason: 'non_identity_label_text' };
    if (alphaCount < 3) {
      return { isValid: false, needsReview: false, reason: 'insufficient_alphabetic_content' };
    }
    if (/\b(?:identification\s+of\s+packaging|unit\s+code\s+in\s+the|first\s+two\s+characters|characters\s+of\s+lot|comparative\s+chart|protein\s+content\s+in|serving\s+size|approximate\s+values)\b/i.test(str)) {
      return { isValid: false, needsReview: false, reason: 'packaging_boilerplate_not_product' };
    }
    const shortFragCount = tokens.filter((t) => t.replace(/[^a-zA-Z]/g, '').length <= 2).length;
    const hasClippedTwoChar = tokens.some((t) => /^[A-Z][a-z]$/.test(t.replace(/[^a-zA-Z]/g, '')));
    if (tokens.length >= 4 && (shortFragCount / tokens.length > 0.50 || (hasClippedTwoChar && shortFragCount >= 2))) {
      return { isValid: false, needsReview: false, reason: 'fragment_dominated' };
    }
    const needsReview = Number(confidence || 0) < 0.75 || (tokens.length >= 3 && (shortFragCount >= 2 || hasClippedTwoChar));
    return { isValid: true, needsReview, reason: null };
  }

  // Manufacturer fallback check
  // eslint-disable-next-line no-misleading-character-class -- count Devanagari code points including combining marks for OCR noise screening.
  const words = str.match(/[a-zA-Z\u0900-\u097F]{3,}/g) || [];
  if (words.length < 2) {
    return { isValid: false, needsReview: false, reason: 'insufficient_words' };
  }
  return { isValid: true, needsReview: Number(confidence || 0) < 0.75, reason: null };
}

/**
 * Distinguishes printed package MRP from online Blinkit selling prices,
 * discount prices, barcodes, phone numbers, and unrelated numbers.
 * @param {string} text - Raw OCR text
 * @returns {Object} { packageMRP, onlineSellingPrice, originalValue, confidence, isAmbiguous, notVisible, uncertainCorrection }
 */
export function extractMRP(text) {
  if (!text || typeof text !== 'string' || text.trim().length === 0) {
    return {
      packageMRP: null,
      onlineSellingPrice: null,
      originalValue: null,
      confidence: 0,
      isAmbiguous: false,
      notVisible: true,
      uncertainCorrection: false,
      remarks: 'MRP not visible in provided image — upload back/side label image.',
    };
  }

  const lines = text.replace(/((?:\brs\.?|₹|\binr)\s*\d+)\s*\.\s+(\d{2})\b/gi, '$1.$2').split('\n').map(l => l.trim()).filter(Boolean);
  const cleanedText = safeContextualClean(text).replace(/((?:\brs\.?|₹|\binr)\s*\d+)\s*\.\s+(\d{2})\b/gi, "$1.$2");

  // 1. Strict Physical Package MRP regex (requires packaging context)
  // 1. Strict Physical Package MRP regex (requires packaging context)
  // Handles optional "(Incl. of all taxes)" between MRP and amount, spaced "M R P", and common OCR currency glyphs (₹, ¥, ?, Z, 2 before X.XX)
  const packageMrpRegex = /(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price|max\.?\s*retail\s*price)(?:\s*\(?\s*(?:incl\.?|inclusive)\s*(?:of\s*)?(?:all\s*|al\s*)?tax(?:es|e|s)?\s*\)?)?\s*[:\-;|]?\s*(?:\b(?:rs\.?|inr|re\.?)|₹|[?*=¥£€]|(?:[zZ2]\s+(?=\d+\.\d{2})))?\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/-)?(?:\s*\(?(?:incl\.?|inclusive)\s*(?:of\s*)?(?:all\s*|al\s*)?tax(?:es|e|s)?\)?)?/i;

  // OCR variant where "MRP" was read as "MAP" or "MRF" AND paired with tax inclusion clause or explicit currency glyph
  const ocrMrpVariantRegex = /\b(?:m\.?\s*a\.?\s*p\.?|m\.?\s*r\.?\s*f\.?)\s*[:\-;|]?\s*(?:\b(?:rs\.?|inr|re\.?)|₹|[?*=¥£€zZ]|(?:2\s+(?=\d+\.\d{2})))\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/-)?(?:\s*\(?(?:incl\.?|inclusive)\s*(?:of\s*)?(?:al[l]?\s*)?(?:tax(?:es|e|s)?|tas[e]?|es)\)?)?/i;

  // Also check for "Inclusive of all taxes" trailing clause or trailing "(MRP)" which confirms printed package price
  const taxClauseRegex = /(?:\b(?:rs\.?|inr)|₹|[?*=¥£€zZ])\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b\s*(?:\/-)?\s*\(?(?:incl\.?|inclusive)\s*(?:of\s*)?(?:al[l]?\s*)?(?:tax(?:es|e|s)?|tas[e]?|es)\)?/i;
  const trailingMrpRegex = /(?:\b(?:rs\.?|inr)|₹)\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b\s*(?:\/-)?\s*\(?\s*(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price)\s*\)?/i;

  let packageMRP = null;
  let onlineSellingPrice = null;
  let originalValue = null;
  let confidence = 0;
  let isAmbiguous = false;
  let uncertainCorrection = false;

  // Strip parenthetical USP/unit-rate annotations like "(Rs.0.28/g)" before scanning MRP values
  const stripInlineUsp = (s) => s.replace(/\(\s*(?:rs\.?|inr|₹)\s*[\d., ]+[^)\n]*\)/gi, ' ').replace(/\(\s*(?:rs\.?|inr|₹)?\s*[\d.,]+\s*\/\s*(?:kg|g|gm|gms|ml|l|ltr|unit|pc|100\s*g|100\s*ml)\s*\)/gi, ' ');

  const cleanedForMrp = stripInlineUsp(cleanedText);
  const pkgMatch =
    cleanedForMrp.match(packageMrpRegex) ||
    cleanedForMrp.match(ocrMrpVariantRegex) ||
    cleanedForMrp.match(taxClauseRegex) ||
    cleanedForMrp.match(trailingMrpRegex);

  // Multi-line MRP lookahead:
  // Associate nearby price with MRP header across lines if not matched on single line
  let multiLineMatch = null;
  if (!pkgMatch) {
    const scanLookaheadLine = (headerLine, candidateLine) => {
      if (/^(?:usp|unit\s*sale\s*price)\b/i.test(candidateLine)) return null;
      if (/^(?:batch|lot|b\.?\s*no|\(?incl|\(?inclusive|usp|unit\s*sale\s*price|for\s*sale)/i.test(candidateLine) &&
          !/(?:rs\.?|₹|inr)\s*[\d,]+/i.test(candidateLine)) {
        return null;
      }
      const lineNoUsp = stripInlineUsp(candidateLine);
      const explicitMatch = lineNoUsp.match(/(?:\b(?:rs\.?|inr|re\.?)|₹)\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/-)?/i);
      const fallbackMatch = explicitMatch ? null : lineNoUsp.match(/^\s*([\d,]+(?:\.\d{1,2})?)(?!\d|\s*(?:%|percent|off))\b(?:\s*\/-)?$/i);
      const priceMatch = explicitMatch || fallbackMatch;
      if (!priceMatch || !priceMatch[1]) return null;

      const rawDigits = priceMatch[1];
      if (isNonPriceIdentifier(rawDigits, lineNoUsp) ||
          /\b(?:\d{1,2}\/\d{2,4}|\d{1,2}%\s*off|discount|save|cal|kcal|g|ml|kg|l)\b/i.test(lineNoUsp)) {
        return null;
      }
      const parsedVal = parseFloat(rawDigits.replace(/,/g, ''));
      if (!(parsedVal > 0 && parsedVal < 100000)) return null;
      const hasExplicitCurrency = Boolean(explicitMatch);
      const isSingleDigitNoDecimal = parsedVal < 10 && !/\.\d{1,2}/.test(rawDigits);
      if (isSingleDigitNoDecimal && !hasExplicitCurrency) return null;

      return {
        packageMRP: `₹${rawDigits}`,
        originalValue: `${headerLine}\n${candidateLine}`,
        confidence: isSingleDigitNoDecimal ? 0.65 : (hasExplicitCurrency ? 0.95 : 0.78),
        isAmbiguous: isSingleDigitNoDecimal,
        hasExplicitCurrency,
        rawDigits,
      };
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (/(?:m\.?\s*r\.?\s*p\.?|maximum\s*retail\s*price|max\.?\s*retail\s*price)\b/i.test(line)) {
        const candidates = [];
        for (let j = i + 1; j < Math.min(i + 7, lines.length); j++) {
          const hit = scanLookaheadLine(line, lines[j]);
          if (hit) candidates.push(hit);
        }
        for (let j = i - 1; j >= Math.max(0, i - 7); j--) {
          const hit = scanLookaheadLine(line, lines[j]);
          if (hit) candidates.push(hit);
        }
        if (candidates.length > 0) {
          candidates.sort((a, b) => Number(b.hasExplicitCurrency) - Number(a.hasExplicitCurrency) || b.confidence - a.confidence);
          multiLineMatch = candidates[0];
          break;
        }
      }
    }
  }

  // Detect online e-commerce / shopping app UI chrome context (word-bounded so "Vitamins" etc. never match)
  const isBlinkitContext = /\b(?:blinkit|zepto|instamart|swiggy|bigbasket|jiomart|amazon|flipkart)\b|\bdeliver(?:y|ing)?\s+in\s+\d+\s*mins?\b|\badd\s+to\s+cart\b|\bview\s+cart\b|\bcheckout\b|\b\d{1,2}%\s*off\b|\bsave\s*(?:\b(?:rs\.?)|₹)/i.test(cleanedText);

  // Find all standalone currency/price candidates (word-bounded rs/inr so "Sugars 9" never matches)
  const standalonePriceRegex = /(?:\b(?:rs\.?|inr)|₹)\s*([\d,]+(?:\.\d{1,2})?)/gi;
  const standaloneMatches = [];

  for (const line of lines) {
    const lineNoUsp = stripInlineUsp(line);
    if (/\b(?:unit\s*sale\s*price|usp)\b|(?:per|\/)\s*(?:kg|g|gm|gms|ml|l|ltr|litre|unit|pc|100\s*g|100\s*ml)\b/i.test(lineNoUsp)) {
      continue;
    }
    let match;
    while ((match = standalonePriceRegex.exec(lineNoUsp)) !== null) {
      const numStr = match[1];
      // Filter out barcodes, PIN codes, phone numbers
      if (!isNonPriceIdentifier(numStr, lineNoUsp)) {
        const parsedNum = parseFloat(numStr.replace(/,/g, ''));
        if (parsedNum > 0 && parsedNum < 100000) {
          standaloneMatches.push({
            fullMatch: match[0],
            amount: parsedNum,
            lineText: line,
          });
        }
      }
    }
  }

  if (pkgMatch && pkgMatch[1]) {
    let rawDigits = pkgMatch[1];
    // Repair OCR decimal comma (e.g. "32,00" -> "32.00") while keeping thousands ("1,200") untouched
    if (/^\d+,\d{2}$/.test(rawDigits)) {
      rawDigits = rawDigits.replace(',', '.');
    }
    const parsedMrpVal = parseFloat(rawDigits.replace(/,/g, ''));
    if (!isNonPriceIdentifier(rawDigits, pkgMatch[0]) && parsedMrpVal > 0 && parsedMrpVal < 100000) {
      packageMRP = `₹${rawDigits}`;
      originalValue = pkgMatch[0].trim();
      const isSingleDigitNoDecimal = parsedMrpVal < 10 && !/\.\d{1,2}/.test(rawDigits);
      if (isSingleDigitNoDecimal) {
        isAmbiguous = true;
        confidence = 0.65;
      } else {
        confidence = 0.95;
      }

      // Check if raw text had an optical character fix
      if (/l\d+/i.test(text) && packageMRP) {
        uncertainCorrection = true;
      }

      // Check if there is an online selling price in addition to package MRP (e.g. on Blinkit screenshots)
      if (isBlinkitContext && standaloneMatches.length > 0) {
        const otherPrices = standaloneMatches.filter(m => m.amount !== parsedMrpVal);
        if (otherPrices.length > 0) {
          onlineSellingPrice = `₹${otherPrices[0].amount}`;
        }
      }
    }
  } else if (multiLineMatch) {
    packageMRP = multiLineMatch.packageMRP;
    originalValue = multiLineMatch.originalValue;
    confidence = multiLineMatch.confidence;
    isAmbiguous = Boolean(multiLineMatch.isAmbiguous);
    if (isBlinkitContext && standaloneMatches.length > 0) {
      const otherPrices = standaloneMatches.filter(m => m.amount !== parseFloat(multiLineMatch.rawDigits.replace(/,/g, '')));
      if (otherPrices.length > 0) {
        onlineSellingPrice = `₹${otherPrices[0].amount}`;
      }
    }
  } else if (isBlinkitContext && standaloneMatches.length > 0) {
    // In e-commerce screenshot without explicit printed package MRP:
    // The price shown is an online selling / discount price, NOT statutory package MRP.
    onlineSellingPrice = `₹${standaloneMatches[0].amount}`;
    packageMRP = null;
    confidence = 0;
    // Do not fabricate an MRP or assume online price is package MRP!
  } else if (standaloneMatches.length === 1 && !isBlinkitContext) {
    // Single unlabeled currency price on a physical product photo:
    // Surface detected price with Needs Review status so inspector can confirm if printed MRP.
    packageMRP = `₹${standaloneMatches[0].amount}`;
    isAmbiguous = true;
    originalValue = standaloneMatches[0].fullMatch;
    confidence = 0.65;
  } else if (standaloneMatches.length > 1) {
    // Multiple unlabeled prices: strictly ambiguous
    isAmbiguous = true;
    confidence = 0.40;
  }

  const notVisible = !packageMRP && !isAmbiguous;

  let remarks = 'Extracted from physical package label';
  if (notVisible) {
    remarks = isBlinkitContext
      ? `Online selling price ${onlineSellingPrice || ''} detected — verify printed MRP on back/side label`
      : 'MRP not visible in provided image — upload back/side label image.';
  } else if (isAmbiguous && !packageMRP) {
    remarks = 'Manual Verification Required — Multiple prices detected without explicit MRP attribution.';
  } else if (isAmbiguous && packageMRP) {
    remarks = 'Currency price detected without explicit "MRP" prefix — please verify printed MRP.';
  } else if (onlineSellingPrice) {
    remarks = `Package MRP: ${packageMRP} (Online Selling Price: ${onlineSellingPrice})`;
  }

  return {
    packageMRP,
    onlineSellingPrice,
    originalValue,
    confidence,
    isAmbiguous,
    notVisible,
    uncertainCorrection,
    remarks,
  };
}

/**
 * Extracts Net Quantity from text (e.g., "500 g", "1 kg", "250 ml", "1 L", "100 ml", "2 pcs")
 * Safeguarded against nutrition tables, micronutrients (mg), zero values, barcodes, and serial digits.
 * @param {string} text
 * @returns {Object} { value, originalValue, confidence, uncertainCorrection, notDetectedReason }
 */
export function extractNetQuantity(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0, uncertainCorrection: false };
  }

  const cleanedText = safeContextualClean(text);
  const unitPattern = '(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit)';

  const normalizeUnit = (rawUnit) => {
    const u = rawUnit.toLowerCase();
    if (['g', 'gm', 'gms', 'gram', 'grams'].includes(u)) return 'g';
    if (['l', 'ltr', 'ltrs', 'litre', 'liter', 'litres', 'liters'].includes(u)) return 'L';
    if (u === 'ml') return 'ml';
    if (u === 'kg') return 'kg';
    if (u === 'mg') return 'mg';
    if (['pcs', 'pc', 'pieces', 'nos', 'units', 'unit', 'n'].includes(u)) return 'pcs';
    return u;
  };

  // Boundary allows metric unit '℮'/'e' (e.g. "100ge"), while guarding against partial English words on liter units ("5 Le")
  const boundary = '(?=[℮e]|[^a-z0-9-]|-(?!\\d)|$)';

  // 1. Prioritize explicitly labeled Net Quantity / Weight / Volume lines
  const labeledUnitPattern = '(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit|n)';
  const labeledQtyRegex = new RegExp(
    `(?:net\\s*(?:qty|quantity|wt\\.?|weight|vol\\.?|volume|content\\.?)|n\\.?\\s*w\\.?|quantity|weight|volume|qty)[:\\-\\.\\|]?\\s*(\\d+(?:\\.\\d+)?)\\s*${labeledUnitPattern}${boundary}`,
    'i'
  );
  const labeledMatch = cleanedText.match(labeledQtyRegex);
  if (labeledMatch && parseFloat(labeledMatch[1]) > 0) {
    const unit = normalizeUnit(labeledMatch[2]);
    return {
      value: `${labeledMatch[1]} ${unit}`,
      originalValue: labeledMatch[0].trim(),
      confidence: 0.96,
      uncertainCorrection: false,
    };
  }

  // 1b. Promo composite format (e.g. "225 g (200g+25g)*")
  const promoCompositeRegex = new RegExp(
    `(\\d+(?:\\.\\d+)?)\\s*${unitPattern}\\s*\\(\\s*\\d+(?:\\.\\d+)?\\s*${unitPattern}\\s*\\+\\s*\\d+(?:\\.\\d+)?\\s*${unitPattern}\\s*\\)`,
    'i'
  );
  const promoCompositeMatch = cleanedText.match(promoCompositeRegex);
  if (promoCompositeMatch && parseFloat(promoCompositeMatch[1]) > 0) {
    const unit = normalizeUnit(promoCompositeMatch[2]);
    return {
      value: `${promoCompositeMatch[1]} ${unit}`,
      originalValue: promoCompositeMatch[0].trim(),
      confidence: 0.92,
      uncertainCorrection: false,
    };
  }

  // 2. Fallback: scan lines for standalone SI unit quantity while skipping nutrition tables, RDA lines & USP rates
  const standaloneQtyRegex = new RegExp(`(\\d+(?:\\.\\d+)?)\\s*${unitPattern}${boundary}`, 'i');
  const standaloneQtyGlobalRegex = new RegExp(`\\b(\\d+(?:\\.\\d+)?)\\s*${unitPattern}${boundary}`, 'gi');
  const nutritionOrRateRegex = /\b(?:(?:per|por|p[eo]r)\s*100|(?:per|por|p[eo]r)\s*s[eo]rve|servings?|pack\s*:\s*\d+|energy|protein|carbohydrate|carbs|sugar|added\s*sugars?|fat|total\s*fat|saturated|trans|cholesterol|fibre|fiber|sodium|iodine|lodine|iodate|potassium|calcium|iron|magnesium|zinc|vitamin|kcal|mcg|µg|rda|nutritional?|approx(?:imate)?|unit\s*sale\s*price|usp|extra|free|bonus|get\s+\d+)\b|(?:per|por|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l)\b|\[\s*\d{1,3}\s*\]|\(\s*%\s*\)/i;

  // Standalone quantity numbers without 'Net Qty' prefix require packaging context
  // or a direct clean quantity declaration input so wall/desk noise is not falsely extracted
  const isDirectQuantityDeclaration = /^\s*(?:\b(?:net|qty|quantity|wt|volume)|[n.\s]*w[.\s]*)?[:\-.]?\s*\d+(?:\.\d+)?\s*[a-zA-Z℮e\s.,/()-]+\s*$/i.test(cleanedText);
  const hasPackagingContext = isDirectQuantityDeclaration || /\b(?:net\s*(?:qty|quantity|wt|weight|vol|volume|content)|m\.?\s*r\.?\s*p|maximum\s*retail|pkg|pack|packaging|mfg|best\s*before|use\s*by|fssai|salt|rice|oil|soap|sugar|atta|flour|tea|coffee|biscuit|soya|chunks)\b/i.test(cleanedText);

  if (hasPackagingContext) {
    const lines = cleanedText.split('\n').map(l => l.trim()).filter(Boolean);
    for (const line of lines) {
      if (nutritionOrRateRegex.test(line)) continue;

      // Skip lines listing multiple nutrient quantities (e.g. "0 g, Carbohydrate 0 g" or "38000 mg ... 2 mg")
      const multiMatches = line.match(standaloneQtyGlobalRegex) || [];
      if (multiMatches.length > 1) continue;

      const match = line.match(standaloneQtyRegex);
      if (match) {
        const numericVal = parseFloat(match[1]);
        if (isNaN(numericVal) || numericVal <= 0) continue; // Reject "0 g" / zero-value nutrition noise

        const unit = normalizeUnit(match[2]);
        // Unlabeled "mg" is micronutrient content; unlabeled small gram amounts (< 50g) without 'Net' prefix are nutrition facts/serving noise
        if (unit === 'mg') continue;
        if (unit === 'g' && numericVal < 50 && !/\b(?:net|qty|quantity|wt|weight|content)\b/i.test(line)) continue;
        if (unit === 'L' && (/\bL-\d+/i.test(line) || /\b\d+(?:\.\d+)?\s*le\b/i.test(line))) continue;

        const hasExplicitLabel = /\b(?:net|qty|quantity|wt|weight|vol|volume|content)\b/i.test(line);
        return {
          value: `${match[1]} ${unit}`,
          originalValue: match[0].trim(),
          confidence: hasExplicitLabel ? 0.85 : (isDirectQuantityDeclaration ? 0.85 : 0.72),
          uncertainCorrection: false,
          manualVerificationRequired: !hasExplicitLabel && !isDirectQuantityDeclaration,
        };
      }
    }
  }

  const hasNetQtyHeading = /\bnet\s*(?:qty|quantity|wt|weight|vol|volume)\b/i.test(cleanedText);
  return {
    value: null,
    originalValue: null,
    confidence: 0,
    uncertainCorrection: false,
    notDetectedReason: hasNetQtyHeading
      ? 'NET QUANTITY label detected, but unit value could not be read clearly — enter manually or upload a sharper close-up.'
      : 'Net Quantity not detected in provided image',
  };
}

/**
 * Extracts Manufacturer / Packer / Marketer details from text
 * Filters out statutory FSSAI and telephone noise and stops before adjacent declarations.
 * Supports prefixes (Mfd by, Packed by, Factory) and company suffixes (Pvt. Ltd., Limited, LLP, Industries).
 * @param {string} text
 * @returns {Object} { value, originalValue, confidence }
 */
export function extractManufacturer(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0 };
  }

  const mfgRegex = /(?:(?:manufactured|mfd\.?|mfg\.?|marketed|mktd\.?|mkt\.?|packed|pkd\.?|imported|distributed|bottled|blended)(?:\s*(?:&|and|\/|,)\s*(?:manufactured|mfd\.?|mfg\.?|marketed|mktd\.?|mkt\.?|packed|pkd\.?|imported|distributed|bottled|blended))*\s*(?:by|at)|(?:mf[gqd]|mi[gq]|mit|mk[tdc])\.?\s*by(?=\s*[:-]|\s+[A-Z])|(?:manufacturer|packer|importer|factory(?:\s*address)?|regd\.?\s*(?:office|off\.?)))[:-]?\s*([^\n]+(?:\r?\n+[^\n]+){0,3})/gi;

  const stopLineRegex = /^(?:country\s*of\s*origin|made\s*in|consumer\s*care|customer\s*care|toll\s*free|helpline|m\.?\s*r\.?\s*p|maximum\s*retail|net\s*(?:qty|quantity|wt|weight|vol)|best\s*before|use\s*(?:by|before)|date\s*of|(?:mfg|mfd|mkt|mfq|mit|mig|miq|mkc)\.?\s*by|packed\s*by|pkd\.?\s*by|manufactured\s*by|marketed\s*by|for\s*repacking|unit\s*sale\s*price|usp|fssai\s*lic(?:ense)?\s*no|month\s*(?:&|and)\s*year|batch|lot\s*no)/i;

  const candidates = [];
  let match;
  while ((match = mfgRegex.exec(text)) !== null) {
    if (!match[1]) continue;
    const rawLines = match[1].split('\n').map(l => l.trim()).filter(Boolean);
    const keptLines = [];
    for (const line of rawLines) {
      const normalizedLine = line.replace(/^[^a-zA-Z0-9]+/, '').trim();
      if (stopLineRegex.test(normalizedLine) || /^(?:ingredients|nutrition|allergen|comparative\s+chart|protein\s+content|serving)\b/i.test(normalizedLine)) break;
      // Strip trailing OCR artifact pipe/punctuation noise
      const cleanedLine = normalizedLine.replace(/\s*[|~]+\s*$/, '').replace(/,\s*$/, '').trim();
      if (cleanedLine) keptLines.push(cleanedLine);
    }

    const rawVal = cleanManufacturerLead(keptLines.join(', ').replace(/\s+/g, ' ').replace(/^[:\-,\s]+/, '').trim());
    if (rawVal.length > 4 && !rawVal.includes("@") && !/^\d+$/.test(rawVal) && /[a-zA-Z]{3,}/.test(rawVal)) {
      const hasPin = /\b\d{3}\s?\d{3}\b/.test(rawVal) ? 1 : 0;
      const hasOrg = /\b(?:ltd|limited|pvt|private|inc|corp|agro|foods|chemicals|consumer|products|industries|india)\b/i.test(rawVal) ? 1 : 0;
      const score = hasPin * 30 + hasOrg * 20 + Math.min(rawVal.length, 120);
      candidates.push({
        value: rawVal,
        originalValue: match[0].trim(),
        confidence: MANUFACTURER_ADDRESS_RE.test(rawVal) ? 0.92 : 0.70,
        manualVerificationRequired: !MANUFACTURER_ADDRESS_RE.test(rawVal) || /[|[\]@]|\b(?:lot\s+no|characters?\s+of|approx\.?\s+values|nutrition|serving)\b/i.test(rawVal),
        score,
      });
    }
  }

  if (candidates.length > 0) {
    candidates.sort((a, b) => b.score - a.score);
    const best = candidates[0];
    return {
      value: best.value,
      originalValue: best.originalValue,
      confidence: best.confidence,
      manualVerificationRequired: best.manualVerificationRequired,
    };
  }

  // 2. Fallback: Search for corporate entities with standard company suffixes
  // (Pvt. Ltd., Private Limited, Limited, Ltd., LLP, Industries)
  const companySuffixRegex = /\b([A-Z0-9&][A-Za-z0-9&.,'\-\s]{1,60}?\b(?:Pvt\.?\s*Ltd\.?|Private\s*Limited|Limited|Ltd\.?|LLP|Industries(?:\s+Ltd\.?)?))(?=\s|[,;:]|$)/i;
  const nonCompanyFilter = /\b(?:limited\s*(?:offer|edition|time|period|stock|warranty)|nutrition|ingredients|directions|storage|instructions|serving)\b/i;

  const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
  const cleanCompanyJunk = (s) =>
    s
      .replace(/^[Ee[\]()\d\s|:\\-]+(?=[A-Z][a-z]{2,})/, '')
      .replace(/(?:[,;\s]+(?:[A-Z]|AAUSERS|[A-Z]{2,5}))+\s*$/g, '')
      .replace(/^[:\-,\s]+|[:\-,\s]+$/g, '')
      .replace(/\s+/g, ' ')
      .trim();

  const companyCandidates = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (stopLineRegex.test(line) || nonCompanyFilter.test(line)) continue;

    const compMatch = line.match(companySuffixRegex);
    if (compMatch && compMatch[1]) {
      const compName = cleanManufacturerLead(cleanCompanyJunk(compMatch[1]));
      if (compName.length >= 4 && /[a-zA-Z]{3,}/.test(compName)) {
        const cleanedFull = cleanManufacturerLead(cleanCompanyJunk(line));
        const nameIndex = cleanedFull.toLowerCase().indexOf(compName.toLowerCase());
        const afterCompany = nameIndex >= 0 ? cleanedFull.slice(nameIndex + compName.length).replace(/^[:;,\s]+/, '').trim() : '';
        let fullVal = compName;
        if (afterCompany && MANUFACTURER_ADDRESS_RE.test(afterCompany) && !nonCompanyFilter.test(afterCompany)) fullVal += `, ${afterCompany}`;
        if (fullVal === compName && i + 1 < lines.length) {
          const nextLine = cleanCompanyJunk(lines[i + 1]);
          if (
            nextLine && MANUFACTURER_ADDRESS_RE.test(nextLine) &&
            !stopLineRegex.test(nextLine) &&
            !nonCompanyFilter.test(nextLine) &&
            !/mrp|net\s*qty|pkg\.?\s*date|use\s*by|best\s*before|\b\d{2}[/.-]\d{2}[/.-]\d{2,4}\b/i.test(nextLine) &&
            !/^\d+(?:\.\d+)?\s*(?:kg|g|gm|gms|ml|l|ltr|pcs)\b/i.test(nextLine)
          ) {
            fullVal = `${compName}, ${nextLine}`;
          }
        }
        if (fullVal.length >= 4) {
          const hasPin = /\b\d{6}\b/.test(fullVal);
          const hasLeadingNoise = /\[|\b(?:AAUSERS)\b/.test(line);
          companyCandidates.push({
            value: fullVal,
            originalValue: line,
            score: (hasPin ? 20 : 0) + (fullVal.length > compName.length + 5 ? 10 : 0) - (hasLeadingNoise ? 5 : 0),
          });
        }
      }
    }
  }

  if (companyCandidates.length > 0) {
    companyCandidates.sort((a, b) => b.score - a.score);
    return {
      value: companyCandidates[0].value,
      originalValue: companyCandidates[0].originalValue,
      confidence: MANUFACTURER_ADDRESS_RE.test(companyCandidates[0].value) ? 0.90 : 0.70,
      manualVerificationRequired: true,
    };
  }

  return { value: null, originalValue: null, confidence: 0 };
}

/**
 * Extracts Manufacturing/Packaging and Expiry/Use-By dates
 * Supports MM/YYYY, DD/MM/YYYY, MMM/YY (SEP/26, AUG/28), Date of Packing/Packaging, and Best Before periods.
 * @param {string} text
 * @returns {Object} { manufactureDate, expiryDate }
 */
export function extractDates(text) {
  if (!text || typeof text !== 'string') {
    return {
      manufactureDate: { value: null, originalValue: null, confidence: 0 },
      expiryDate: { value: null, originalValue: null, confidence: 0 },
    };
  }

  const datePattern = '(\\d{2}[\\/.\\-]\\d{2}[\\/.\\-]\\d{2,4}|\\d{2}[\\/.\\-]\\d{4}|\\d{2}[\\/.\\-]\\d{2}|[a-z]{3,9}\\s*[\\-,\\/\\s]?\\s*\\d{2,4})';
  const mfgRegex = new RegExp(
    `(?:(?:date|month\\s*(?:&|and)\\s*year)\\s*of\\s*(?:import|manufacture|mfg|packing|packaging|pac\\s*kaging|pkg)|(?:mfg|mfd|manufactured|packed|packing|packaging|pac\\s*kaging|pkd|pkg|import(?:ed)?)\\.?\\s*(?:date|on)?)\\s*[:\\-~\\s]*${datePattern}`,
    'i'
  );
  const expRegex = new RegExp(
    `(?:best\\s*before|use\\s*(?:by|before)|exp\\.?\\s*date|expiry\\s*date|exp|expiry|bb)\\s*[:\\-~\\s]*(${datePattern.slice(1, -1)}|\\d+\\s*(?:months?|days?|years?)\\s*(?:from\\s*(?:date\\s*of\\s*)?(?:packaging|packing|pkg|manufacture|mfg|mfd))?)`,
    'i'
  );

  const normalizeMatchedDate = (raw) => {
    const trimmed = raw.trim();
    // Uppercase month abbreviations like "sEp/26" -> "SEP/26" while keeping duration statements readable
    if (/^[a-z]{3,9}\s*[-,/]\s*\d{2,4}$/i.test(trimmed)) {
      return trimmed.toUpperCase().replace(/\s+/g, '');
    }
    return trimmed;
  };

  let mfgMatch = text.match(mfgRegex);
  let expMatch = text.match(expRegex);

  // Chronological columnar fallback when date labels appear separately from date rows
  let mfgResult = mfgMatch
    ? { value: normalizeMatchedDate(mfgMatch[1]), originalValue: mfgMatch[0].trim(), confidence: 0.90 }
    : { value: null, originalValue: null, confidence: 0 };
  let expResult = expMatch
    ? { value: normalizeMatchedDate(expMatch[1]), originalValue: expMatch[0].trim(), confidence: 0.90 }
    : { value: null, originalValue: null, confidence: 0 };

  if (!mfgResult.value || !expResult.value) {
    const hasMfgHeader = /(?:date\s*of\s*(?:manufacture|mfg|packing|packaging|pkg)|(?:mfg|mfd|pkd|pkg)\s*\.?\s*date)/i.test(text);
    const hasExpHeader = /(?:best\s*before|use\s*by|exp\.?\s*date|expiry\s*date)/i.test(text);
    if (hasMfgHeader && hasExpHeader) {
      const dateCandidates = [];
      const standaloneDateRegex = /\b(\d{2})[/.-](\d{2})[/.-](\d{2,4})\b/g;
      let dm;
      while ((dm = standaloneDateRegex.exec(text)) !== null) {
        const d = parseInt(dm[1], 10);
        const m = parseInt(dm[2], 10);
        let y = parseInt(dm[3], 10);
        if (y < 100) y += y < 50 ? 2000 : 1900;
        if (d >= 1 && d <= 31 && m >= 1 && m <= 12 && y >= 2000 && y <= 2099) {
          dateCandidates.push({
            raw: dm[0],
            key: y * 10000 + m * 100 + d,
          });
        }
      }
      if (dateCandidates.length >= 2) {
        dateCandidates.sort((a, b) => a.key - b.key);
        const earliest = dateCandidates[0];
        const latest = dateCandidates[dateCandidates.length - 1];
        if (earliest.key < latest.key) {
          if (!mfgResult.value) {
            mfgResult = { value: earliest.raw, originalValue: earliest.raw, confidence: 0.82 };
          }
          if (!expResult.value) {
            expResult = { value: latest.raw, originalValue: latest.raw, confidence: 0.82 };
          }
        }
      }
    }
  }

  return {
    manufactureDate: mfgResult,
    expiryDate: expResult,
  };
}

/**
 * Extracts Consumer Care / Helpline details (phone, toll-free, email, or multi-line care block)
 * @param {string} text
 * @returns {Object} { value, originalValue, confidence }
 */
export function extractConsumerCare(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0 };
  }

  // 1. Direct single-line match (preserves exact phone / email extraction for standard labels)
  const careRegex = /(?:consumer|customer|helpline|care|feedback|toll\s*free)\s*(?:no\.?|number|cell|desk|details|email|toll\s*free|:|-)*\s*([+\d][\d\s-]{7,14}|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})/i;
  const directMatch = text.match(careRegex);

  // 2. Multi-line / noisy OCR Toll-Free & Email search (handles "CONSUMER CARE DETAILS: ...\nTOLL FREE NUMBER: 1800 108 4488\nEMAIL: care@tataconsumer.com")
  const tollFreeMatch = text.match(/(?:(?:t?o?ll|0ll)\s*free(?:\s*(?:no\.?|number))?\s*[:-]?\s*)?(1[89]00[\s-]?\d{3,4}[\s-]?\d{3,4})/i);
  const labeledPhoneMatch = text.match(/(?:helpline|customer\s*care|consumer\s*care|call\s*(?:us)?|toll\s*free)\s*(?:no\.?|number|cell|:|-)*\s*([+\d][\d\s-]{7,14})/i);
  const emailMatch = text.match(/(?:e-?mail\s*[:-]?\s*)?([a-z0-9._%+-]+@[a-z0-9.-]+\.\s*[a-z]{2,})/i);

  const phoneRaw = directMatch && /^[+\d]/.test(directMatch[1].trim())
    ? directMatch[1].trim()
    : tollFreeMatch?.[1]?.trim() || labeledPhoneMatch?.[1]?.trim() || null;

  const emailRaw = emailMatch?.[1]
    ? emailMatch[1].replace(/\s+/g, '').trim()
    : (directMatch && directMatch[1].includes('@') ? directMatch[1].trim() : null);

  // Avoid combining unrelated parts when direct match alone already matched cleanly without separate email
  if (phoneRaw && emailRaw) {
    const combined = `${phoneRaw} | ${emailRaw}`;
    return {
      value: combined,
      originalValue: combined,
      confidence: 0.90,
    };
  }

  if (directMatch && directMatch[1]) {
    return {
      value: directMatch[1].trim(),
      originalValue: directMatch[0].trim(),
      confidence: 0.88,
    };
  }

  if (phoneRaw) {
    return {
      value: phoneRaw,
      originalValue: tollFreeMatch?.[0]?.trim() || labeledPhoneMatch?.[0]?.trim() || phoneRaw,
      confidence: 0.88,
    };
  }

  if (emailRaw) {
    return {
      value: emailRaw,
      originalValue: emailMatch[0].trim(),
      confidence: 0.85,
    };
  }

  // 3. Fallback: Consumer Care Details block exists with address/executive info even if phone/email partially obscured
  const careBlockMatch = text.match(/(?:consumer|customer)\s*care\s*(?:details|cell|desk|executive)?\s*[:-]?\s*([^\n]+(?:\n[^\n]+){0,2})/i);
  if (careBlockMatch && careBlockMatch[1]) {
    const cleaned = careBlockMatch[1]
      .replace(/\d*\s*\(?\s*servings?\s*per\s*pack[^,\n]*/gi, '')
      .replace(/\n+/g, ', ')
      .replace(/\s+/g, ' ')
      .trim();
    if (cleaned.length > 8 && /[a-zA-Z]{3,}/.test(cleaned)) {
      return {
        value: cleaned,
        originalValue: careBlockMatch[0].trim(),
        confidence: 0.70,
      };
    }
  }

  return { value: null, originalValue: null, confidence: 0 };
}

export function extractBatchNumber(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0 };
  }
  const m = text.match(
    /(?:batch\s*(?:no\.?|number|id)?|lot\s*(?:no\.?|number)|b\.?\s*no\.?)\s*[:-]?\s*([A-Z0-9][A-Z0-9\-/]{1,24})/i
  );
  if (m && m[1]) {
    const code = m[1].trim();
    if (/\d/.test(code) || code.length >= 3) {
      const fullDecl = m[0].replace(/\s+/g, ' ').trim();
      return { value: fullDecl, originalValue: fullDecl, confidence: 0.88 };
    }
  }
  return { value: null, originalValue: null, confidence: 0 };
}

/**
 * Extracts Country of Origin (strictly within the same line to prevent bleed)
 * @param {string} text
 * @returns {Object} { value, originalValue, confidence }
 */
export function extractCountryOfOrigin(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0 };
  }

  const countryRegex = /(?:country\s*of\s*origin|made\s*in|product\s*of)\s*[:-]?\s*([a-zA-Z ]+)/i;
  const match = text.match(countryRegex);

  if (match && match[1]) {
    const country = match[1].trim();
    if (country.length > 2) {
      return {
        value: country,
        originalValue: match[0].trim(),
        confidence: 0.92,
      };
    }
  }

  return { value: null, originalValue: null, confidence: 0 };
}

/**
 * Extracts Unit Sale Price (USP) when declared on label or shopping card
 * @param {string} text
 * @returns {Object} { value, originalValue, confidence }
 */
export function extractUnitSalePrice(text) {
  if (!text || typeof text !== 'string') {
    return { value: null, originalValue: null, confidence: 0 };
  }

  const uspPrefixRegex = /(?:unit\s*sale\s*price|u\.?s\.?p\.?)\s*[:-]?\s*((?:rs\.?|₹|inr)\s*[\d,]+(?:\.\d{1,2})?\s*(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l|ltr|unit|pc)[a-z]*)/i;
  const inlineUspRegex = /\(?\s*((?:rs\.?|₹|inr)\s*[\d,]+(?:\.\d{1,2})?\s*(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|ml|l|unit|pc))\s*\)?/i;

  const match = text.match(uspPrefixRegex) || text.match(inlineUspRegex);
  if (match && match[1]) {
    return {
      value: match[1].trim(),
      originalValue: match[0].trim(),
      confidence: 0.88,
    };
  }

  return { value: null, originalValue: null, confidence: 0 };
}

/**
 * Extracts Product Name and Brand while filtering out mobile status bars,
 * e-commerce UI chrome lines, statutory headers, marketing slogans, and OCR gibberish.
 * @param {string} text
 * @returns {Object} { productName, brand }
 */
export function extractProductNameAndBrand(text, imageType = 'Front Label') {
  if (!text || typeof text !== 'string') {
    return {
      productName: { value: null, originalValue: null, confidence: 0 },
      brand: { value: null, originalValue: null, confidence: 0 },
    };
  }

  const isNoiseOrChromeLine = (line) => {
    if (!line || line.length < 3 || isNonProductIdentityLine(line)) return true;
    // Mobile status bar time, signal/battery indicators (e.g. "2:17 al 56 E10", "10:45 5G 84%")
    if (/^\d{1,2}[:.]\d{2}\b/.test(line)) return true;
    if (/\b(?:lte|volte|4g|5g|wifi|kb\/s|mb\/s)\b/i.test(line)) return true;
    if (/^\d{1,3}\s*%$/.test(line)) return true;

    // Reject OCR border/symbol gibberish containing backslash, pipe, angle brackets, or excessive symbols
    if (/[\\|<>[\]{}=~]/.test(line)) return true;

    // Require genuine 3+ letter words containing at least one vowel (rejects gibberish like "v. ay AND \ . ps" or "cnccmmee")
    const rawTokens = line.split(/\s+/).filter(Boolean);
    const validWords = [];
    let noiseTokens = 0;

    for (const tok of rawTokens) {
      const stripped = tok.replace(/^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$/g, '');
      if (!stripped) {
        noiseTokens++;
        continue;
      }
      const isValidWord =
        (/^[a-zA-Z]{3,}$/.test(stripped) && /[aeiouy]/i.test(stripped) && !/[bcdfghjklmnpqrstvwxz]{5,}/i.test(stripped)) ||
        /^(?:mp|1l|\d+(?:\.\d+)?(?:g|kg|ml|l))$/i.test(stripped);

      if (isValidWord) {
        validWords.push(stripped);
      } else {
        noiseTokens++;
      }
    }

    if (validWords.length === 0) return true;
    // Reject lines dominated by short fragments/noise (e.g. "v. ay AND . ps", "Lon -", "s ITE > red")
    if (noiseTokens >= validWords.length && validWords.length <= 2) return true;
    if (/^\d+\s+\d*\(/.test(line) || /\bservings?\b/i.test(line)) return true;

    // Reject lines with multiple 1-2 letter fragments (e.g. "Sera ANE TAN Sm Ya ee") unless a commodity keyword is present
    const commodityKeywordRegex = /\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|juice|shampoo|toothpaste|detergent|iodised|evaporated|refined|commodity|kettle|toaster|mixer|charger|cable|bulb|speaker|bottle|container)\b/i;
    const shortLetterTokens = rawTokens.filter(t => t.replace(/[^a-zA-Z]/g, '').length <= 2);
    if (shortLetterTokens.length >= 2 && !commodityKeywordRegex.test(line)) {
      return true;
    }
    if (rawTokens.length > 2 && (shortLetterTokens.length / rawTokens.length) > 0.30 && !commodityKeywordRegex.test(line)) {
      return true;
    }
    if (rawTokens.length >= 3) {
      const t1 = rawTokens[rawTokens.length - 1].replace(/[^a-zA-Z]/g, '');
      const t2 = rawTokens[rawTokens.length - 2].replace(/[^a-zA-Z]/g, '');
      if (t1.length <= 2 && t2.length <= 2 && !commodityKeywordRegex.test(line)) {
        return true;
      }
    }

    // Reject single-word lines that are just generic stopwords or short non-product tokens
    if (validWords.length === 1 && rawTokens.length === 1 && /^(?:and|the|for|with|from|made|only|this|that|less|more|high|scan|visit)$/i.test(validWords[0])) {
      return true;
    }

    // E-commerce UI chrome lines
    if (/\b(?:blinkit|zepto|instamart|swiggy|bigbasket|jiomart|amazon|flipkart|deliver(?:y|ing)?\s+in|add\s+to\s+cart|view\s+cart|checkout|product\s+details|key\s+features|highlights|ratings?\s*(?:&|and)?\s*reviews?|you\s+save|buy\s+now|out\s+of\s+stock|in\s+stock|free\s+delivery|see\s+all|view\s+all|\d+%\s*off)\b/i.test(line)) {
      return true;
    }
    if (/^(?:blinkit|search|cart|home|deliver|mins|add|checkout|bill|order|total|save|discount|ratings?|reviews?|share|back)$/i.test(line)) {
      return true;
    }

    // Statutory / non-title packaging section lines & marketing/instructional boilerplate
    if (/^(?:net\s*(?:qty|quantity|wt|weight|vol|volume|content)|m\.?\s*r\.?\s*p|maximum\s*retail|incl\.?\s*of|inclusive\s*of|mfg|mfd|mkt|mfq|mit|mig|date\s*of|packed|packing|packaging|pkd|best\s*before|use\s*by|exp|expiry|manufactured|marketed|imported|distributed|fssai|lic\.?\s*no|batch|lot\s*no|country\s*of\s*origin|made\s*in|consumer\s*care|customer\s*care|toll\s*free|helpline|email|ingredients|nutrition|nutritional|serving|servings|energy|protein|carbohydrate|allergen|storage|directions|caution|warning|unit\s*sale\s*price|usp|barcode|rs\.?|₹|inr|did\s*you\s*know|also\s*explore|for\s*repacking|please\s*scan|see\s*the\s*first|letters\s*of|for\s*guidelines|please\s*visit|store\s*in|keep\s*away|approximate\s*values|per\s*serve|comparative\s*chart|defatted)\b/i.test(line)) {
      return true;
    }
    if (/\b(?:repacking\s*unit|qr\s*code|batch\s*no|approximate\s*values|servings\s*per\s*pack|recyclable\s*pack|cleaner\s*environment|energy\s*savings|direct\s*heat|cool\s*and\s*dry|only\s*a\s*brand\s*name|true\s*nature|years\s*of\s*trust|mental\s*development|active\s*health|ancient\s*wisdom|with\s*the\s*goodness|right\s*amount\s*of\s*iodine|\binformation\b|identification\s+of\s+packaging|unit\s+code\s+in\s+the|first\s+two\s+characters|characters\s+of\s+lot|protein\s+content\s+in|comparative\s+chart)\b/i.test(line)) {
      return true;
    }

    // Pure numeric / price / quantity lines
    if (/^(?:[₹$€£]|rs\.?|inr)?\s*[\d,.\-/]+\s*(?:kg|g|gm|gms|ml|l|ltr|pcs)?$/i.test(line)) {
      return true;
    }

    return false;
  };

  // Safe OCR repair for common packaging commodity words (e.g. "lodised" -> "Iodised")
  const cleanTitle = (s) => s.replace(/\blodised\b/g, 'Iodised').replace(/\b(soya|soy)\s*[iIl]?([cg])hunks\b/gi, '$1 Chunks').replace(/[’‘®™©]+$/g, '').replace(/\s+/g, ' ').trim();
  const isFront = /front/i.test(imageType);
  const brandPattern = /\b(?:tata|amul|aashirvaad|fortune|parle|britannia|haldiram|nestle|dabur|patanjali|nutrela|dmart|d-mart|premia|itc|dettol|colgate|lifebuoy|surf\s*excel|freshglow|saffola|everest|catch|mdh|maggi|sunfeast|kissan)\b/i;
  const identityCommodity = /\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|juice|shampoo|toothpaste|detergent|iodised|evaporated|refined|soya|soy|chunks|granules|jeera|cumin|turmeric|haldi|coriander|spices?|chilli|chilly|besan|ghee|paneer|curd|cheese|noodles|ketchup|sauce|pickle|honey|oats|muesli|cornflakes|vermicelli|sanitizer|cleaner|lotion|wash|paste|snacks?|pasta|chocolate|cookies?|wipes|batteries|pens?|pencils?|notebook|tissues|kettle|toaster|mixer|charger|cable|bulb|headphones|earphones|speaker|iron|fan|bottle|container|pressure cooker|towel|shoes|shirt|socks)\b/i;
  const empty = () => ({ value: null, originalValue: null, confidence: 0 });
  const makeBrand = (value, confidence, uncertain = false) => value && assessDeclarationValueQuality('brand', value, confidence).isValid
    ? { value, originalValue: value, confidence, manualVerificationRequired: uncertain || confidence < 0.75 }
    : empty();

  const allLines = text.split('\n').map(l => l.trim()).filter(Boolean);
  const adIndex = allLines.findIndex(l => /\b(?:also\s+available|other\s+variants|try\s+our)\b/i.test(l));
  const rawLines = adIndex < 0 ? allLines : allLines.slice(0, adIndex);
  const candidates = [];
  let explicitBrand = null;
  let observedBrand = null;
  for (let i = 0; i < rawLines.length; i++) {
    const raw = rawLines[i];
    const explicit = raw.match(/^(?:product\s*name|name\s*of\s*(?:the\s*)?(?:product|commodity)|generic\s*name|commodity\s*name)\s*[:=-]\s*(.+)$/i);
    if (explicit && assessDeclarationValueQuality('productName', cleanTitle(explicit[1]), 0.90).isValid) candidates.push({name: cleanTitle(explicit[1]), original: explicit[1], score: 150, confidence: 0.90, explicit: true});
    const labelBrand = raw.match(/^(?:brand(?:\s*name)?)\s*[:=-]\s*(.+)$/i);
    if (labelBrand && !isNonProductIdentityLine(labelBrand[1])) explicitBrand = makeBrand(cleanTitle(labelBrand[1]), 0.88);
    const clean = cleanTitle(raw);
    const known = clean.match(brandPattern);
    if (!known || isNonProductIdentityLine(clean) || clean.toLowerCase() !== known[0].toLowerCase()) continue;
    observedBrand ||= makeBrand(known[0], isFront ? 0.88 : 0.70, !isFront);
    // Adjacent printed brand and commodity lines are stronger than paragraphs.
    const next = rawLines[i + 1] && cleanTitle(rawLines[i + 1]);
    if (next && !isNoiseOrChromeLine(next) && identityCommodity.test(next) && next.split(/\s+/).length <= 6) {
      candidates.push({name: `${clean} ${next}`, original: `${raw}\n${rawLines[i+1]}`, score: 125, confidence: 0.88, repaired: next.toLowerCase().replace(/\s+/g, '') !== rawLines[i+1].toLowerCase().replace(/\s+/g, '')});
    }
  }

  // Recover a clean front-label commodity name from an explicit pack-size suffix.
  // Preserve the original OCR evidence; do not mark the recovered title verified.
  if (isFront) {
    for (const raw of rawLines) {
      const sizedTitle = raw.match(/^([A-Za-z]{2,}(?:\s+[A-Za-z]{2,}){0,5})\s+[-–—]\s*(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)\s*(?:kg|g|gm|grams?|ml|l|litres?|liters?)$/i);
      if (!sizedTitle || isNonProductIdentityLine(raw)) continue;
      const name = cleanTitle(sizedTitle[1]);
      if (identityCommodity.test(name) && !isNoiseOrChromeLine(name) && !/\b(?:get|free|extra|save|offer|net|weight|quantity|per|serving|contains?)\b/i.test(name)) {
        candidates.push({ name, original: raw, score: 110, confidence: 0.78, repaired: true });
      }
    }
  }

  // 1. Check inline brand/product mentions inside sentences (e.g. "3 | Tata Salt is made with...", "nd Tata Salt is made with...")
  for (const rawLine of rawLines) {
    const inlineMatch = rawLine.match(/\b([A-Z][a-zA-Z0-9&'.-]{1,18}(?:\s+[A-Z][a-zA-Z0-9&'.-]{1,18}){1,3})\s+(?:is\s+made\s+with|provides|contains|'s\s+recyclable)\b/);
    if (inlineMatch && inlineMatch[1] && !isNoiseOrChromeLine(inlineMatch[1]) && (brandPattern.test(inlineMatch[1]) || identityCommodity.test(inlineMatch[1])) && !isNonProductIdentityLine(rawLine)) {
      const cleaned = cleanTitle(inlineMatch[1]);
      candidates.push({
        name: cleaned,
        score: 88,
        confidence: 0.85,
      });
    }
  }

  // 2. Score standalone non-noise lines (prefer clean early title lines & commodity keywords)
  const commodityKeywordRegex = /\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|juice|shampoo|toothpaste|detergent|iodised|evaporated|refined|commodity|soya|chunks|granules|jeera|cumin|turmeric|haldi|coriander)\b/i;

  const cleanLines = rawLines.filter(l => !/^(?:brand(?:\s*name)?|product\s*name|name\s*of\s*(?:the\s*)?(?:product|commodity)|generic\s*name|commodity\s*name)\s*[:=-]/i.test(l) && !isNoiseOrChromeLine(cleanTitle(l)));
  cleanLines.forEach((line, idx) => {
    const cleaned = cleanTitle(line).replace(/[\s:;,\-•·]+$/, '').trim();
    const words = cleaned.split(/\s+/).filter(Boolean);
    if (words.length === 0) return;
    const hasCommodity = identityCommodity.test(cleaned) || commodityKeywordRegex.test(cleaned) ? 1 : 0;
    const isSentence = /\b(?:is|are|was|with|that|owing|please|visit|scan)\b/i.test(cleaned) && words.length > 5;
    if (/[:;]|\b(?:and|or|brand|with|of)\s*$/i.test(cleaned)) return;
    if (isSentence || (words.length > 7) || (!hasCommodity && words.length === 1)) return;
    if (words.length > 2 && /\b(?:in|of|for|and)\b/i.test(cleaned) && /[,;]/.test(cleaned)) return;

    const strayNoiseCount = words.filter(w => !/^[a-zA-Z]{2,}[®™©.,-]*$/.test(w) && !/^\d+(?:\.\d+)?(?:g|kg|ml|l)$/i.test(w)).length;
    const clippedTwoCharCount = words.filter(w => /^[A-Z][a-z]$/.test(w.replace(/[^a-zA-Z]/g, ''))).length;

    // Early lines on the label strongly correlate with product title; penalize lines with OCR junk/clipped tokens
    let score = 50 - Math.min(idx * 4, 24) - strayNoiseCount * 12 - clippedTwoCharCount * 18;
    if (words.length >= 2 && words.length <= 6) score += 20;
    if (words.length === 1) score -= 12;
    if (hasCommodity) score += 22;
    if (brandPattern.test(cleaned)) score += 28;

    const conf = strayNoiseCount >= 2 || clippedTwoCharCount >= 1 || (words.length === 1 && !hasCommodity) ? 0.60 : 0.80;

    candidates.push({
      name: cleaned,
      score,
      confidence: conf,
      original: line,
      repaired: cleaned.toLowerCase().replace(/\s+/g, '') !== line.toLowerCase().replace(/\s+/g, ''),
    });
  });

  const recognizedBrandRegex = /\b(?:tata|amul|aashirvaad|fortune|parle|britannia|haldiram|nestle|dabur|patanjali|nutrela|itc|dettol|colgate|lifebuoy|surf\s*excel|freshglow|saffola|everest|catch|mdh|maggi|sunfeast|kissan)\b/i;

  candidates.sort((a, b) => b.score - a.score);
  for (const best of candidates) {
    const hasCommodity = identityCommodity.test(best.name);
    const brandMatch = best.name.match(recognizedBrandRegex) || best.name.match(brandPattern);
    const words = best.name.split(/\s+/).filter(Boolean);
    const isTitleCase = words.length >= 2 && words.length <= 6 && words.every(w => /^[A-Z][a-zA-Z0-9&'.-]{2,}$/.test(w) || /^\d+(?:\.\d+)?(?:g|kg|ml|l)$/i.test(w));
    const hasBrand = Boolean(brandMatch);
    // No arbitrary first token as a confirmed brand, and no generic paragraph as a product name.
    if (!(best.explicit || hasCommodity || (isFront && isTitleCase && best.score >= 70))) continue;
    const conf = best.repaired ? Math.min(best.confidence, 0.69) : (!best.explicit && !hasBrand && !(isFront && hasCommodity && isTitleCase) ? Math.min(best.confidence, 0.69) : best.confidence);
    const nameCheck = assessDeclarationValueQuality('productName', best.name, conf);
    if (!nameCheck.isValid) continue;
    const brand = explicitBrand?.value ? explicitBrand : (brandMatch ? makeBrand(brandMatch[0], isFront ? 0.85 : 0.70, !isFront) : observedBrand || empty());
    return {
      productName: { value: best.name, originalValue: best.original || best.name, confidence: conf, manualVerificationRequired: Boolean(best.repaired || !best.explicit && !isFront || nameCheck.needsReview || conf < 0.75) },
      brand,
    };
  }
  return { productName: empty(), brand: explicitBrand?.value ? explicitBrand : observedBrand || empty() };
}

/**
 * Resolves normalized bounding box (percentages 0-100) for a detected declaration
 * by finding matching OCR line(s) and computing their union bounding box.
 * @param {Array<Object>} lines - Array of Tesseract line objects with { text, bbox: {x0, y0, x1, y1} }
 * @param {RegExp|Function|string} matcher - Match condition for the line(s)
 * @param {{ width: number, height: number }} dimensions - OCR canvas dimensions in pixels
 * @param {Object} [options={}] - Options (e.g. multiLine: boolean, padX: number, padY: number)
 * @returns {Object|null} Normalized bounding box or null if no reliable match
 */
export function resolveFieldBoundingBox(lines, matcher, dimensions, options = {}) {
  if (!lines || !Array.isArray(lines) || lines.length === 0) return null;
  const { width = 0, height = 0 } = dimensions || {};
  if (width <= 0 || height <= 0) return null;

  const { multiLine = false, padX = 0.5, padY = 0.5 } = options;

  const matchedLines = [];

  for (const line of lines) {
    if (!line || !line.bbox || typeof line.text !== 'string') continue;
    const lineText = line.text.trim();
    if (!lineText) continue;

    let isMatch = false;
    if (typeof matcher === 'function') {
      isMatch = matcher(lineText, line);
    } else if (matcher instanceof RegExp) {
      isMatch = matcher.test(lineText);
    } else if (typeof matcher === 'string' && matcher.trim()) {
      isMatch = lineText.toLowerCase().includes(matcher.toLowerCase());
    }

    if (isMatch) {
      matchedLines.push(line);
      if (!multiLine) break; // single line match is enough
    }
  }

  if (matchedLines.length === 0) return null;

  // Compute union bounding box across matched lines
  let minX0 = Infinity;
  let minY0 = Infinity;
  let maxX1 = -Infinity;
  let maxY1 = -Infinity;

  for (const line of matchedLines) {
    const { x0 = 0, y0 = 0, x1 = 0, y1 = 0 } = line.bbox || {};
    if (x0 < minX0) minX0 = x0;
    if (y0 < minY0) minY0 = y0;
    if (x1 > maxX1) maxX1 = x1;
    if (y1 > maxY1) maxY1 = y1;
  }

  if (minX0 >= maxX1 || minY0 >= maxY1) return null;

  // Convert to normalized percentages (0-100%)
  const rawX = (minX0 / width) * 100;
  const rawY = (minY0 / height) * 100;
  const rawWidth = ((maxX1 - minX0) / width) * 100;
  const rawHeight = ((maxY1 - minY0) / height) * 100;

  // Add small visual padding & clamp inside [0, 100]
  const clampedX = Math.max(0, Math.round((rawX - padX) * 10) / 10);
  const clampedY = Math.max(0, Math.round((rawY - padY) * 10) / 10);
  const clampedWidth = Math.min(100 - clampedX, Math.round((rawWidth + 2 * padX) * 10) / 10);
  const clampedHeight = Math.min(100 - clampedY, Math.round((rawHeight + 2 * padY) * 10) / 10);

  if (clampedWidth <= 0 || clampedHeight <= 0) return null;

  return {
    x: clampedX,
    y: clampedY,
    width: clampedWidth,
    height: clampedHeight,
    isRealCoordinate: true,
    matchedLineCount: matchedLines.length,
    pixelBox: {
      x0: minX0,
      y0: minY0,
      x1: maxX1,
      y1: maxY1,
    },
  };
}

/**
 * Detects whether OCR text contains genuine packaged commodity indicators
 * (statutory keywords, commodity terms, brand names, or decoded barcode/QR).
 * Prevents hallucinating fake products from empty room/wall/face camera shots.
 */
export function isGenuineProductLabel(rawText, barcodes = []) {
  if (barcodes && barcodes.some(b => b?.detected && b?.data)) {
    return true;
  }
  if (!rawText || typeof rawText !== 'string') return false;
  const text = rawText.trim();
  if (text.length < 5) return false;

  // 1. Statutory packaging declarations
  const statutoryRegex = /\b(?:m\.?\s*r\.?\s*p|maximum\s*retail\s*price|incl\.?\s*of\s*all\s*tax(?:es)?|net\s*(?:qty|quantity|wt|weight|vol|volume|content)|mfg|mfd|mkt|mktd|packed\s*by|manufactured\s*by|marketed\s*by|best\s*before|use\s*by|date\s*of\s*(?:pkg|packing|packaging|mfg)|expiry\s*date|exp\s*date|consumer\s*care|customer\s*care|toll\s*free|helpline|fssai|lic\.?\s*no|batch|lot|country\s*of\s*origin|made\s*in\s*india|unit\s*sale\s*price|usp|commodity|packaged)\b|(?:rs\.?|₹|inr)\s*\d+/i;
  if (statutoryRegex.test(text)) return true;

  // 2. Packaging commodities and established brands
  const commodityRegex = /\b(?:salt|iodised|vacuum\s*evaporated|sugar|rice|atta|flour|wheat|refined\s*oil|mustard\s*oil|sunflower\s*oil|soyabean\s*oil|soap|detergent|shampoo|toothpaste|tea|coffee|biscuit|biscuits|milk|butter|cheese|ghee|dal|noodles|chips|spices|masala|turmeric|chilli|coriander|tata|amul|aashirvaad|fortune|parle|britannia|haldiram|nestle|dabur|patanjali|itc|dettol|colgate|lifebuoy|surf\s*excel)\b/i;
  if (commodityRegex.test(text)) return true;

  // 3. Minimum text coherence: needs at least 5 meaningful words (>= 4 letters) and good coherence ratio
  const coherentWords = text.match(/\b[a-zA-Z]{4,}\b/g) || [];
  const tokens = text.split(/\s+/).filter(Boolean);
  if (coherentWords.length >= 5 && (coherentWords.length / tokens.length) >= 0.35) {
    return true;
  }

  return false;
}

/**
 * Master parser for real user uploaded images.
 * STRICTLY NO HARDCODED DEMO FALLBACKS!
 * @param {string} rawText - Actual OCR text extracted from image
 * @param {Object} [imageMeta={}] - image metadata (imageId, imageType, lines, dimensions, etc.)
 * @returns {Object} Extracted fields object with source attribution and real bounding boxes
 */
export function parseRealImageDeclarations(rawText, imageMeta = {}) {
  const text = rawText || '';
  const sourceImageId = imageMeta.imageId || 'IMG-01';
  const sourceImageType = imageMeta.imageType || 'Front Label';
  const lines = imageMeta.lines || [];
  const dimensions = imageMeta.dimensions || { width: 0, height: 0 };

  const isGenuine = isGenuineProductLabel(text, imageMeta.barcodes || []);
  if (!isGenuine) {
    return {
      rawOCRText: text,
      isGenuineProduct: false,
      productName: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No genuine product label detected in image. Please point camera directly at a product package with clear text (MRP, Net Qty, Brand).',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      brand: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      netQuantity: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      mrp: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      manufacturer: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      manufactureDate: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      expiryDate: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      consumerCare: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      countryOfOrigin: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
      unitSalePrice: {
        value: null,
        confidence: 0,
        status: 'NOT_DETECTED',
        remarks: 'No product label detected in image.',
        boundingBox: null,
        imageRegion: null,
        sourceImageId,
        sourceImageType,
      },
    };
  }

  const mrpRes = extractMRP(text);
  const qtyRes = extractNetQuantity(text);
  const mfgRes = extractManufacturer(text);
  const datesRes = extractDates(text);
  const careRes = extractConsumerCare(text);
  const countryRes = extractCountryOfOrigin(text);
  const batchRes = extractBatchNumber(text);
  const nameRes = extractProductNameAndBrand(text, sourceImageType);
  const uspRes = extractUnitSalePrice(text);
  // The parser score is an upper bound, not a measured OCR probability.
  // Never advertise a high-confidence identity from a weak or unanchored OCR line.
  const evidenceLines = lines.filter(line => Number.isFinite(line?.confidence) && line.confidence >= 0);
  if (evidenceLines.length) {
    for (const field of [nameRes.productName, nameRes.brand, mfgRes]) {
      if (!field.value) continue;
      const pieces = String(field.originalValue || field.value).toLowerCase().split(/\n+/).map(part => part.trim()).filter(Boolean);
      const matches = pieces.map(piece => evidenceLines.filter(line => {
        const printed = String(line.text || '').toLowerCase().trim();
        return printed && (printed.includes(piece) || (printed.length >= 4 && piece.includes(printed)));
      }));
      const cap = matches.some(group => !group.length) ? 0.69 : Math.min(...matches.map(group => Math.max(...group.map(line => Math.min(1, line.confidence / 100)))));
      field.confidence = Math.min(field.confidence, cap);
      field.manualVerificationRequired ||= field.confidence < 0.75;
    }
  }


  // Match genuine OCR bounding boxes against lines
  const mrpAmount = mrpRes.packageMRP ? mrpRes.packageMRP.replace(/[^0-9.]/g, '') : null;
  const mrpBbox = mrpRes.packageMRP
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          const hasKeyword = /m\.?\s*r\.?\s*p|m\.?\s*a\.?\s*p|maximum\s*retail|incl.*tax/i.test(lower);
          const hasAmount = mrpAmount ? lower.includes(mrpAmount) : false;
          return hasKeyword || hasAmount;
        },
        dimensions
      )
    : null;

  const qtyBbox = qtyRes.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          const qVal = (qtyRes.value || '').toLowerCase();
          return lower.includes(qVal) || /net\s*(?:qty|quantity|wt|weight|vol|volume)/i.test(lower);
        },
        dimensions
      )
    : null;

  const nameBbox = nameRes.productName.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          const pName = (nameRes.productName.value || '').toLowerCase();
          return lower === pName || (pName.length > 5 && lower.includes(pName.slice(0, 10))) || String(nameRes.productName.originalValue || '').toLowerCase().split(/\n+/).some(part => part.trim().length >= 3 && lower.includes(part.trim()));
        },
        dimensions, { multiLine: true }
      )
    : null;

  const brandBbox = nameRes.brand.value ? resolveFieldBoundingBox(lines, l => l.toLowerCase().includes(nameRes.brand.value.toLowerCase()), dimensions) : null;

  const mfgBbox = mfgRes.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /(?:mfd|mfg|mkt|mfq|mit|mig)\.?\s*by|manufactured|marketed|packed\s*by|imported\s*by|packer/i.test(lower) ||
            (mfgRes.value && lower.includes(mfgRes.value.slice(0, 15).toLowerCase()))
          );
        },
        dimensions,
        { multiLine: true }
      )
    : null;

  const mfgDateBbox = datesRes.manufactureDate.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /(?:mfg|mfd|packed|packing|packaging|pac\s*kaging|pkd|pkg|date\s*of\s*(?:manufacture|packing|packaging|pkg))/i.test(lower) &&
            lower.includes(datesRes.manufactureDate.value.toLowerCase())
          );
        },
        dimensions
      )
    : null;

  const expDateBbox = datesRes.expiryDate.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /exp|expiry|best\s*before|use\s*by|bb/i.test(lower) &&
            lower.includes(datesRes.expiryDate.value.toLowerCase())
          );
        },
        dimensions
      )
    : null;

  const careBbox = careRes.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /consumer|customer|helpline|care|feedback|toll\s*free|0ll\s*free|email/i.test(lower) ||
            lower.includes(careRes.value.toLowerCase())
          );
        },
        dimensions,
        { multiLine: true }
      )
    : null;

  const countryBbox = countryRes.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /country\s*of\s*origin|made\s*in|product\s*of/i.test(lower) &&
            lower.includes(countryRes.value.toLowerCase())
          );
        },
        dimensions
      )
    : null;

  const uspBbox = uspRes.value
    ? resolveFieldBoundingBox(
        lines,
        (l) => {
          const lower = l.toLowerCase();
          return (
            /unit\s*sale\s*price|u\.?s\.?p|(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|ml|l|unit|pc)/i.test(lower) ||
            lower.includes(uspRes.value.toLowerCase())
          );
        },
        dimensions
      )
    : null;

  // MRP field formatting & remarks
  let mrpField = {
    value: null,
    originalValue: mrpRes.originalValue || null,
    confidence: 0,
    status: 'NOT_DETECTED',
    onlineSellingPrice: mrpRes.onlineSellingPrice || null,
    remarks: mrpRes.remarks,
    boundingBox: null,
    imageRegion: null,
    sourceImageId,
    sourceImageType,
  };

  if (mrpRes.packageMRP) {
    mrpField = {
      value: mrpRes.packageMRP,
      originalValue: mrpRes.originalValue,
      confidence: mrpRes.confidence,
      ...(mrpRes.isAmbiguous ? { status: 'NEEDS_REVIEW', manualVerificationRequired: true } : {}),
      onlineSellingPrice: mrpRes.onlineSellingPrice || null,
      remarks: mrpRes.remarks,
      uncertainCorrection: mrpRes.uncertainCorrection,
      boundingBox: mrpBbox,
      imageRegion: mrpBbox,
      sourceImageId,
      sourceImageType,
    };
  } else if (mrpRes.isAmbiguous) {
    mrpField = {
      value: null,
      originalValue: mrpRes.originalValue,
      confidence: mrpRes.confidence,
      status: 'NEEDS_REVIEW',
      remarks: mrpRes.remarks,
      manualVerificationRequired: true,
      boundingBox: null,
      imageRegion: null,
      sourceImageId,
      sourceImageType,
    };
  }

  // Quantity field formatting
  let qtyField = {
    value: null,
    originalValue: null,
    confidence: 0,
    status: 'NOT_DETECTED',
    remarks: qtyRes.notDetectedReason || 'Net Quantity not detected in provided image',
    boundingBox: null,
    imageRegion: null,
    sourceImageId,
    sourceImageType,
  };

  if (qtyRes.value) {
    qtyField = {
      value: qtyRes.value,
      originalValue: qtyRes.originalValue,
      confidence: qtyRes.confidence,
      ...(qtyRes.manualVerificationRequired ? { manualVerificationRequired: true } : {}),
      remarks: 'Extracted from label',
      boundingBox: qtyBbox,
      imageRegion: qtyBbox,
      sourceImageId,
      sourceImageType,
    };
  }

  return {
    rawOCRText: text,
    productName: {
      ...nameRes.productName,
      boundingBox: nameBbox,
      imageRegion: nameBbox,
      sourceImageId,
      sourceImageType,
    },
    brand: {
      ...nameRes.brand,
      boundingBox: brandBbox,
      imageRegion: brandBbox,
      sourceImageId,
      sourceImageType,
    },
    netQuantity: qtyField,
    mrp: mrpField,
    manufacturer: mfgRes.value
      ? {
          ...mfgRes,
          boundingBox: mfgBbox,
          imageRegion: mfgBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Manufacturer not detected in provided image',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    manufactureDate: datesRes.manufactureDate.value
      ? {
          ...datesRes.manufactureDate,
          boundingBox: mfgDateBbox,
          imageRegion: mfgDateBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Manufacturing date not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    expiryDate: datesRes.expiryDate.value
      ? {
          ...datesRes.expiryDate,
          boundingBox: expDateBbox,
          imageRegion: expDateBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Expiry date not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    consumerCare: careRes.value
      ? {
          ...careRes,
          boundingBox: careBbox,
          imageRegion: careBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Consumer care not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    batchNumber: batchRes.value
      ? {
          ...batchRes,
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Batch / Lot number not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    countryOfOrigin: countryRes.value
      ? {
          ...countryRes,
          boundingBox: countryBbox,
          imageRegion: countryBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Country of origin not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
    unitSalePrice: uspRes.value
      ? {
          ...uspRes,
          boundingBox: uspBbox,
          imageRegion: uspBbox,
          sourceImageId,
          sourceImageType,
        }
      : {
          value: null,
          originalValue: null,
          confidence: 0,
          status: 'NOT_DETECTED',
          remarks: 'Unit Sale Price not detected',
          boundingBox: null,
          imageRegion: null,
          sourceImageId,
          sourceImageType,
        },
  };
}
