/**
 * 小程序统一安全导航（10 层页面栈自动降级 redirectTo + 冷启动就绪门控）。
 */
export const MAX_PAGE_STACK = 10;

function dispatch(wxApi, method, url) {
  return new Promise((resolve, reject) => {
    wxApi[method]({
      url,
      success: () => resolve(undefined),
      fail: () => reject(new Error('页面跳转失败')),
    });
  });
}

export function createNavigator({ wxApi, getCurrentPagesFn, ensureAppReady, isLoggedIn }) {
  return async function navigateSafe(url, { requiresAuth = false } = {}) {
    await ensureAppReady();
    if (requiresAuth && !isLoggedIn()) {
      await dispatch(wxApi, 'redirectTo', `/pages/login/index?redirect=${encodeURIComponent(url)}`);
      return 'redirectTo:login';
    }
    const stackLen = getCurrentPagesFn().length;
    if (stackLen >= MAX_PAGE_STACK) {
      await dispatch(wxApi, 'redirectTo', url);
      return 'redirectTo:stack_full';
    }
    await dispatch(wxApi, 'navigateTo', url);
    return 'navigateTo';
  };
}
