/**
 * 小程序二维分页控制器：先置 loadingMore 防重入，仅按页路径增量 setData。
 */

function initialPaginationState() {
  return { listPages: /** @type {any[]} */ ([]), page: 0, hasMore: true, loadingMore: false, errorMessage: null };
}

function isPageData(data) {
  return Array.isArray(data?.items) && Number.isSafeInteger(data.page?.totalPages) && data.page.totalPages >= 0;
}

export function createMiniPagination(fetchPage) {
  const data = initialPaginationState();
  let activeToken = 0;

  async function loadNext(setData) {
    if (data.loadingMore || !data.hasMore) return { skipped: true };
    const nextPage = data.page + 1;
    const token = ++activeToken;
    data.loadingMore = true;
    data.errorMessage = null;
    setData({ loadingMore: true, errorMessage: null });

    let res;
    try {
      res = await fetchPage(nextPage);
    } catch {
      res = { ok: false, error: { message: '加载失败，请重试' } };
    }
    if (token !== activeToken) return { stale: true };
    data.loadingMore = false;

    if (res?.ok !== true || !isPageData(res.data)) {
      data.errorMessage = res?.ok === false && typeof res.error?.message === 'string'
        ? res.error.message : '返回的分页数据格式不正确，请重试';
      setData({ loadingMore: false, errorMessage: data.errorMessage });
      return { ok: false };
    }
    const pageIndex = nextPage - 1;
    data.listPages[pageIndex] = res.data.items;
    data.page = nextPage;
    data.hasMore = nextPage < res.data.page.totalPages;
    setData({
      [`listPages[${pageIndex}]`]: res.data.items,
      page: data.page,
      hasMore: data.hasMore,
      loadingMore: false,
      errorMessage: null,
    });
    return { ok: true };
  }

  function reset(setData) {
    activeToken += 1;
    Object.assign(data, initialPaginationState());
    setData(initialPaginationState());
  }

  return { data, loadNext, reset };
}
