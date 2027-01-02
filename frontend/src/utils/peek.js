const PEEK_ENABLED_KEY = "nexara.peek.enabled";

export function isPeekEnabled() {
    try {
        return localStorage.getItem(PEEK_ENABLED_KEY) !== "0";
    } catch {
        return true;
    }
}

export function setPeekEnabled(enabled) {
    try {
        localStorage.setItem(PEEK_ENABLED_KEY, enabled ? "1" : "0");
    } catch {
        // ignore
    }
}
