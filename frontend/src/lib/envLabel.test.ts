import { describe, expect, it } from "vitest";
import { envLabel } from "./envLabel";

describe("envLabel", () => {
  it("shows version and commit of a development backend", () => {
    expect(envLabel({ env: "dev", version: "1.0.0", commit: "011ce7a", dirty: true })).toEqual({ text: "개발 환경 · v1.0.0 · 011ce7a+수정", wrong: false });
    expect(envLabel({ env: "dev", version: "1.0.0", commit: null, dirty: null }).text).toBe("개발 환경 · v1.0.0");
  });
  it("warns when the development screen reaches a production backend", () => {
    expect(envLabel({ env: "development", version: "1.0.0", commit: "011ce7a", dirty: false })).toEqual({ text: "경고: 운영(development) 백엔드에 연결됨", wrong: true });
  });
  it("says it is still checking before the first answer", () => {
    expect(envLabel(null).wrong).toBe(false);
  });
});
