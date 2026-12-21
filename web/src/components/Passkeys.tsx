// Passkeys for signing in to this page (passkeys.py, Nat 2026-12-22): Touch ID or a phone instead of pasting a token.
// Added here, on a page that already has a door (a token, the tailnet, another passkey); listed and revoked here or
// with `relic5 passkey list | revoke <name>` on the hub.
import { useState } from "react";
import { usePoll } from "../api";
import { DataTable } from "./DataTable";
import { LastUsedCell, type LastUsed } from "../views/ConnectView";
import { ago } from "../format";
import { Btn, inputCls, State } from "./ui";

interface PasskeyRow extends LastUsed { name: string; created?: string | null; last_used?: string; rp_id?: string | null }

export function b64uToBuf(s: string): ArrayBuffer {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
  const a = new Uint8Array(b.length);
  for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i);
  return a.buffer;
}

export function bufToB64u(buf: ArrayBuffer): string {
  const a = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < a.length; i++) s += String.fromCharCode(a[i]);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function post<T>(url: string, body: object): Promise<T> {
  const r = await fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || String(r.status));
  return j as T;
}

interface JsonCreateOptions {
  challenge: string; rp: { id: string; name: string }; user: { id: string; name: string; displayName: string };
  pubKeyCredParams: { type: "public-key"; alg: number }[]; timeout?: number;
  excludeCredentials?: { id: string; type: "public-key"; transports?: AuthenticatorTransport[] }[];
  authenticatorSelection?: AuthenticatorSelectionCriteria; attestation?: AttestationConveyancePreference;
}

/** Make a passkey on this device: the hub's options, navigator.credentials.create, the answer back to the hub. */
async function addPasskey(name: string): Promise<void> {
  const o = await post<{ ceremony: string; publicKey: JsonCreateOptions }>("/passkey/register/options", { name });
  const p = o.publicKey;
  const publicKey: PublicKeyCredentialCreationOptions = {
    challenge: b64uToBuf(p.challenge), rp: p.rp, user: { ...p.user, id: b64uToBuf(p.user.id) },
    pubKeyCredParams: p.pubKeyCredParams, timeout: p.timeout, authenticatorSelection: p.authenticatorSelection,
    attestation: p.attestation, excludeCredentials: (p.excludeCredentials ?? []).map(c => ({ ...c, id: b64uToBuf(c.id) })),
  };
  const c = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential | null;
  if (!c) throw new Error("no passkey was made");
  const r = c.response as AuthenticatorAttestationResponse;
  await post("/passkey/register/verify", { ceremony: o.ceremony, credential: {
    id: c.id, rawId: bufToB64u(c.rawId), type: c.type,
    response: { clientDataJSON: bufToB64u(r.clientDataJSON), attestationObject: bufToB64u(r.attestationObject),
                transports: typeof r.getTransports === "function" ? r.getTransports() : [] },
    clientExtensionResults: c.getClientExtensionResults(), authenticatorAttachment: c.authenticatorAttachment ?? null,
  } });
}

export function Passkeys() {
  const p = usePoll<PasskeyRow[] | { error: string }>("/api/passkeys", 0);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const can = typeof window !== "undefined" && !!window.PublicKeyCredential && window.isSecureContext;
  const rows = Array.isArray(p.data) ? p.data : [];
  const denied = p.data && !Array.isArray(p.data) ? p.data.error : null;
  const add = async () => {
    setBusy(true); setMsg(null);
    try {
      await addPasskey(name);
      setMsg({ ok: true, text: `Passkey ${name} added: the sign-in page now offers it on this device.` });
      setName("");
    } catch (e) {
      const err = e as Error;
      setMsg({ ok: false, text: err.name === "NotAllowedError" ? "Cancelled." : err.message });
    }
    setBusy(false);
    p.reload();
  };
  const revoke = async (n: string) => {
    if (!confirm(`Revoke the passkey ${n}? Browsers signed in with it are signed out at once.`)) return;
    const r = await fetch(`/api/passkeys/${encodeURIComponent(n)}`, { method: "DELETE", credentials: "same-origin" });
    if (!r.ok) setMsg({ ok: false, text: (await r.json()).error || String(r.status) });
    p.reload();
  };
  return (
    <>
      <p className="m-0 px-5 pb-3 font-sans text-sm text-muted">
        Sign in to this page with Touch ID or a phone instead of a token. A passkey works on the hub's https:// address only.
      </p>
      {denied ? <State error>{denied}</State> : can ? (
        <form onSubmit={e => { e.preventDefault(); if (name && !busy) add(); }} className="flex flex-wrap items-center gap-3 px-5 pb-4 font-sans">
          <input value={name} onChange={e => setName(e.target.value.toLowerCase())} placeholder="name, e.g. mac or phone"
            pattern="[a-z0-9-]+" maxLength={40} aria-label="Passkey name" className={inputCls + " w-64"} />
          <Btn primary type="submit" disabled={!name || busy}>{busy ? "Waiting for the device…" : "Add a passkey on this device"}</Btn>
        </form>
      ) : (
        <p className="m-0 px-5 pb-4 font-sans text-sm text-muted">
          {window.isSecureContext ? "This browser has no passkey support." : "Open the hub at its https:// address to add a passkey here."}
        </p>
      )}
      {msg && (msg.ok ? <p className="m-0 px-5 pb-3 font-sans text-sm text-soft">{msg.text}</p> : <State error>{msg.text}</State>)}
      <DataTable rows={rows} rowKey={r => r.name} empty="no passkeys yet" cols={[
        { key: "n", head: "name", cell: r => <b>{r.name}</b> },
        { key: "c", head: "created", cell: r => (r.created ? ago(r.created) : "") },
        { key: "l", head: "last used", cell: r => <LastUsedCell r={r} /> },
        { key: "rp", head: "rp_id", cell: r => <span className="font-mono text-xs text-muted">{r.rp_id}</span> },
        { key: "a", head: "", cell: r => <Btn type="button" onClick={() => revoke(r.name)}>Revoke</Btn> },
      ]} />
    </>
  );
}
