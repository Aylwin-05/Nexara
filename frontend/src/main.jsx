import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { Toaster } from "react-hot-toast";
import * as Sentry from "@sentry/react";
import App from "./App";
import "./index.css";
import mobileCss from "./styles/mobile.css?inline";
import { AuthProvider } from "./context/AuthContext";
import CookieConsent from "./components/layout/CookieConsent";
import ErrorBoundary from "./components/layout/ErrorBoundary";
import { applyTheme, getTheme } from "./utils/theme";
import { registerServiceWorker } from "./services/pushService";
import { initAndroidBack } from "./utils/androidBack";
import { isNative } from "./utils/platform";

if (import.meta.env.VITE_SENTRY_DSN) {
    Sentry.init({
        dsn: import.meta.env.VITE_SENTRY_DSN,
        integrations: [Sentry.browserTracingIntegration()],
        environment: import.meta.env.MODE,
        tracesSampleRate: 0.1,
    });
}

// Lazy route chunks append their CSS after the entry stylesheet, so
// mobile.css is injected as a style tag kept last in <head> to make
// its overrides win regardless of which route bundle loaded last.
const mobileStyle = document.createElement("style");
mobileStyle.textContent = mobileCss;
document.head.appendChild(mobileStyle);
new MutationObserver(() => {
    if (document.head.lastElementChild !== mobileStyle) {
        document.head.appendChild(mobileStyle);
    }
}).observe(document.head, { childList: true });

applyTheme(getTheme());

// Flag the document when running inside the native Capacitor
// shell (the runtime injects window.Capacitor there, absent in
// normal browsers). CSS uses it to avoid dynamic-viewport
// quirks of older Android WebViews.
if (isNative()) {
    document.documentElement.classList.add("native");
    initAndroidBack();
} else {
    // Web Push only. In the native shell this registered
    // https://localhost/sw.js inside the WebView, where a service
    // worker is at best dead weight and at worst able to pin a
    // stale bundle. The native shell has no web-push origin.
    void registerServiceWorker();
}

ReactDOM.createRoot(
    document.getElementById("root")
).render(
    <React.StrictMode>
        <ErrorBoundary>
            <BrowserRouter>
                <AuthProvider>
                    <App />
                    <CookieConsent />
                    <Toaster position="top-right" reverseOrder={false} />
                </AuthProvider>
            </BrowserRouter>
        </ErrorBoundary>
    </React.StrictMode>
);
