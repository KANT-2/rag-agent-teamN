/** 화면 테마: system(운영체제 설정) / light / dark. 이 브라우저에 기억한다. */

const THEME_KEY = "rag-lab-theme";

export function savedTheme() {
  try { return localStorage.getItem(THEME_KEY) || "system"; }
  catch { return "system"; }
}

export function applyTheme(theme) {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

export function setTheme(theme) {
  try {
    if (theme === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch { /* 현재 화면에는 적용한다. */ }
  applyTheme(theme);
}
