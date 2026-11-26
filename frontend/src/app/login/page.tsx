"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { Icon } from "@/components/common/Icon";
import { Alert, Button, Field, Loading } from "@/components/common/ui";
import { api, type AuthStatus } from "@/services/api";

/** Only same-site paths are accepted as the post-login destination (no open redirect). */
function safeNext(v: string | null): string {
  return v && v.startsWith("/") && !v.startsWith("//") && !v.startsWith("/login") ? v : "/";
}

function LoginForm() {
  const next = safeNext(useSearchParams().get("next"));
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.authStatus().then(
      (s) => (s.authenticated ? window.location.replace(next) : setStatus(s)),
      (e: Error) => setError(e.message),
    );
  }, [next]);

  const setup = status && !status.has_users;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (setup && password !== confirm) return setError("비밀번호 확인이 일치하지 않습니다.");
    setBusy(true);
    try {
      await (setup ? api.setup(username, password, code) : api.login(username, password));
      // Full navigation on purpose: the client router may hold the redirect-to-login it got for
      // this page before the session cookie existed, so a soft navigation can get stuck here.
      window.location.replace(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    // Covers the app shell: nothing behind it is usable before signing in.
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-50 px-4 dark:bg-slate-950">
      <div className="card w-full max-w-sm p-6">
        <div className="mb-5 flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Icon name="audio" className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <p className="font-semibold">AI Work Assistant</p>
            <p className="muted text-xs">{setup ? "처음 사용할 관리자 계정 만들기" : "로그인"}</p>
          </div>
        </div>
        {!status && !error && <Loading />}
        {status && (
          <form onSubmit={submit} className="space-y-4" noValidate>
            {setup && (
              <Alert tone="info" title="아직 계정이 없습니다.">
                Mac mini에서만 볼 수 있는 일회용 설정 코드가 필요합니다. Mac mini의 터미널에서 확인하세요.
                <code className="mt-1 block rounded bg-slate-200 px-1.5 py-1 text-[11px] break-all dark:bg-slate-700">cat {status.setup_code_file}</code>
              </Alert>
            )}
            {setup && (
              <Field label="설정 코드" htmlFor="code">
                <input id="code" className="field font-mono" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} autoFocus />
              </Field>
            )}
            <Field label="사용자 이름" htmlFor="u">
              <input id="u" className="field" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus={!setup} />
            </Field>
            <Field label="비밀번호" htmlFor="p" hint={setup ? "8자 이상" : undefined}>
              <input id="p" type="password" className="field" autoComplete={setup ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            {setup && (
              <Field label="비밀번호 확인" htmlFor="p2">
                <input id="p2" type="password" className="field" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
              </Field>
            )}
            <Button type="submit" className="w-full" loading={busy} disabled={!username || !password || (!!setup && !code)}>
              {setup ? "계정 만들고 시작" : "로그인"}
            </Button>
          </form>
        )}
        {error && (
          <div className="mt-4">
            <Alert title={error} />
          </div>
        )}
        <p className="muted mt-5 text-xs">모든 처리는 이 Mac 안에서만 수행됩니다.</p>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<Loading />}>
      <LoginForm />
    </Suspense>
  );
}
