import { afterEach, describe, expect, it, vi } from "vitest";

async function loadApi({ env = "", stored = null } = {}) {
    vi.resetModules();
    vi.stubEnv("VITE_API_URL", env);
    if (stored === null) {
        window.localStorage.removeItem("nexara.server_url");
    } else {
        window.localStorage.setItem("nexara.server_url", stored);
    }
    return import("./api.js");
}

describe("resolveServer", () => {

    afterEach(() => {
        vi.unstubAllEnvs();
        vi.unstubAllGlobals();
        window.localStorage.clear();
    });

    it("picks the first reachable candidate", async () => {
        vi.stubGlobal("fetch", vi.fn((url) =>
            url.startsWith("http://dead")
                ? Promise.reject(new TypeError("network"))
                : Promise.resolve({})
        ));
        const api = await loadApi({ env: "http://dead:1,http://live:2" });
        await api.resolveServer();
        expect(api.getConfiguredServer()).toBe("http://live:2");
    });

    it("keeps the primary candidate when none respond", async () => {
        vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("network"))));
        const api = await loadApi({ env: "http://dead:1,http://dead2:2" });
        await api.resolveServer();
        expect(api.getConfiguredServer()).toBe("http://dead:1");
    });

    it("skips probing with a single candidate", async () => {
        const fetchSpy = vi.fn();
        vi.stubGlobal("fetch", fetchSpy);
        const api = await loadApi({ env: "http://only:1" });
        await api.resolveServer();
        expect(api.getConfiguredServer()).toBe("http://only:1");
        expect(fetchSpy).not.toHaveBeenCalled();
    });

    it("prefers the runtime override over baked candidates", async () => {
        vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({})));
        const api = await loadApi({
            env: "http://baked:1,http://baked2:2",
            stored: "http://override:9",
        });
        await api.resolveServer();
        expect(api.getConfiguredServer()).toBe("http://override:9");
    });

});
