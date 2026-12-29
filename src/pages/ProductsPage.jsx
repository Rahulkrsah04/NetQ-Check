// ============================================================
// NetQ Check — Master Products Catalog Page
// Real database query for products with search, category filtering & timeline links
// ============================================================

import { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { Package, Search, History, PlusCircle, Filter } from 'lucide-react';
import { StatusBadge } from '../components/ui/StatusBadge';
import BackendErrorBanner from '../components/ui/BackendErrorBanner';
import {
  classifyBackendError,
  fetchProductsFromSQLite,
} from '../services/compliance/pythonComplianceService';
import { PRODUCT_CATEGORIES } from '../services/ruleEngine/productCategories';
import { format } from 'date-fns';

export default function ProductsPage() {
  const [searchTerm, setSearchTerm] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('ALL');
  const [selectedStatus, setSelectedStatus] = useState('ALL');
  const [products, setProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState(null);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const items = await fetchProductsFromSQLite({
        search: searchTerm,
        category: selectedCategory,
        status: selectedStatus,
      });
      setProducts(items);
    } catch (err) {
      setBackendError(classifyBackendError(err));
    } finally {
      setLoading(false);
    }
  }, [searchTerm, selectedCategory, selectedStatus]);

  useEffect(() => {
    loadProducts();
  }, [loadProducts]);

  return (
    <div className="animate-fade-in space-y-6">
      {/* Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Master Products Catalog</h1>
          <p className="page-desc">{products.length} registered prepacked commodity products</p>
        </div>
        <Link to="/scan" className="btn btn-primary flex items-center gap-1.5 shadow-sm">
          <PlusCircle className="w-4 h-4" />
          Scan & Register Product
        </Link>
      </div>

      {/* Filter & Search Bar */}
      <div className="card p-4 space-y-3 sm:space-y-0 sm:flex sm:items-center sm:gap-4">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search by product name, brand, manufacturer or ID..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="form-input pl-9 text-xs"
          />
        </div>

        <div className="flex gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 bg-[var(--bg-main)] px-2.5 py-1 rounded-lg border border-[var(--color-border)]">
            <Filter className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
            <select
              value={selectedCategory}
              onChange={(e) => setSelectedCategory(e.target.value)}
              className="bg-transparent text-xs font-medium text-[var(--text-primary)] focus:outline-none"
            >
              <option value="ALL" className="bg-[var(--bg-main)]">All Categories</option>
              {PRODUCT_CATEGORIES.map(c => (
                <option key={c.id} value={c.id} className="bg-[var(--bg-main)]">{c.name}</option>
              ))}
            </select>
          </div>

          <select
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
            className="form-input text-xs font-medium text-[var(--text-primary)] py-1"
          >
            <option value="ALL">All Statuses</option>
            <option value="COMPLIANT">Compliant</option>
            <option value="NON_COMPLIANT">Non-Compliant</option>
            <option value="NEEDS_REVIEW">Needs Review</option>
          </select>
        </div>
      </div>

      {/* Product Cards Grid */}
      {backendError ? (
        <BackendErrorBanner error={backendError} onRetry={loadProducts} />
      ) : loading ? (
        <div className="card py-12 text-center space-y-2.5">
          <div className="w-7 h-7 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-xs text-[var(--text-secondary)]">Loading product inventory from SQLite...</p>
        </div>
      ) : products.length === 0 ? (
        <div className="card text-center py-12">
          <Package className="w-12 h-12 text-[var(--text-secondary)]/50 mx-auto mb-3" />
          <h3 className="font-semibold text-[var(--text-primary)] text-base">No Products Found</h3>
          <p className="text-[var(--text-secondary)] text-xs mt-1 max-w-md mx-auto">
            {searchTerm || selectedCategory !== 'ALL' || selectedStatus !== 'ALL'
              ? 'No registered products match your search and filter criteria.'
              : 'The master product database is empty. Perform a scan to auto-register products.'}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {products.map(product => {
            const totalScans = product.totalScans || 0;

            return (
              <div key={product.productId} className="card card-hover flex flex-col justify-between">
                <div>
                  {/* Top Bar */}
                  <div className="flex items-start justify-between gap-3 mb-3">
                    <div className="w-12 h-12 bg-[var(--bg-secondary)] rounded-lg flex items-center justify-center flex-shrink-0 border border-[var(--color-border)] overflow-hidden">
                      {product.image && !product.image.startsWith('blob:') ? (
                        <img
                          src={product.image}
                          alt={product.productName}
                          className="w-full h-full object-cover"
                          onError={(e) => {
                            e.currentTarget.style.display = 'none';
                            if (e.currentTarget.parentElement) {
                              e.currentTarget.parentElement.innerHTML = '<svg class="w-6 h-6 text-[var(--text-secondary)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg>';
                            }
                          }}
                        />
                      ) : (
                        <Package className="w-6 h-6 text-[var(--text-secondary)]" />
                      )}
                    </div>
                    <StatusBadge status={product.latestStatus || 'COMPLIANT'} size="sm" />
                  </div>

                  {/* Info */}
                  <h3 className="font-bold text-[var(--text-primary)] text-sm mb-0.5 line-clamp-1">{product.productName}</h3>
                  <div className="text-[11px] text-[var(--text-secondary)] font-semibold mb-3">{product.categoryId}</div>

                  <div className="space-y-1 text-xs text-[var(--text-secondary)] border-t border-[var(--color-border)] pt-2.5">
                    <div className="flex justify-between">
                      <span className="text-[var(--text-secondary)]">Manufacturer</span>
                      <span className="font-semibold text-[var(--text-primary)] truncate max-w-[170px]">{product.manufacturer}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-[var(--text-secondary)]">Brand</span>
                      <span className="font-medium text-[var(--text-primary)]">{product.brand}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-[var(--text-secondary)]">Total Inspections</span>
                      <span className="font-bold text-[var(--text-primary)] flex items-center gap-1">
                        <History className="w-3 h-3 text-[#0F766E] dark:text-[#2DD4BF]" /> {totalScans} Scan(s)
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-[var(--text-secondary)]">Last Scanned</span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {product.lastScannedAt ? format(new Date(product.lastScannedAt), 'dd MMM yyyy') : 'Recently'}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Card Footer Actions */}
                <div className="mt-4 pt-3 border-t border-[var(--color-border)] flex gap-2">
                  <Link
                    to={`/products/${product.productId}`}
                    className="btn btn-secondary btn-sm flex-1 justify-center text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
                  >
                    View Timeline
                  </Link>
                  <Link
                    to="/scan"
                    className="btn btn-primary btn-sm flex-1 justify-center text-xs"
                  >
                    New Scan
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
