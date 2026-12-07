import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./storefront.css";

const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim();
const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const accountPage = window.location.pathname === "/account";
let googleScript;

function requestApi(path, options) {
  return fetch(new URL(path, apiBaseUrl), { ...options, credentials: "include" });
}

function loadGoogle() {
  if (!googleScript) {
    googleScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.onload = () => {
        const identity = window.google?.accounts?.id;
        if (identity) resolve(identity);
        else reject(new Error("Google sign-in is unavailable."));
      };
      script.onerror = () => reject(new Error("Google sign-in could not load. Refresh to try again."));
      document.head.append(script);
    });
  }
  return googleScript;
}

function GoogleButton({ onCredential, onError }) {
  const button = useRef(null);

  useEffect(() => {
    let mounted = true;
    loadGoogle().then((identity) => {
      if (!mounted) return;
      identity.initialize({
        client_id: clientId,
        callback: ({ credential }) => onCredential(credential),
      });
      identity.renderButton(button.current, {
        theme: "outline",
        size: "large",
        text: "continue_with",
      });
    }).catch((error) => {
      if (mounted) onError(error.message);
    });
    return () => { mounted = false; };
  }, [onCredential, onError]);

  return <div ref={button} />;
}

async function getCustomer() {
  const response = await requestApi("/api/auth/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("Your account could not be loaded. Refresh to try again.");
  return response.json();
}

function App() {
  const [customer, setCustomer] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    getCustomer()
      .then((profile) => {
        if (profile && !accountPage) {
          window.location.replace("/account");
        } else if (!profile && accountPage) {
          window.location.replace("/login");
        } else {
          setCustomer(profile);
          setLoading(false);
        }
      })
      .catch((error) => {
        setError(error.message);
        setLoading(false);
      });
  }, []);

  const signIn = useCallback(async (credential) => {
    setError("");
    setBusy(true);
    try {
      const response = await requestApi("/api/auth/google", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ credential }),
      });
      if (!response.ok) {
        const failure = await response.json().catch(() => ({}));
        throw new Error(typeof failure.detail === "string" ? failure.detail : "Sign-in failed. Try again.");
      }
      const profile = await getCustomer();
      if (!profile) throw new Error("Your session could not start. Check that cookies are enabled.");
      window.location.replace("/account");
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }, []);

  async function signOut() {
    setError("");
    setBusy(true);
    try {
      const response = await requestApi("/api/auth/logout", { method: "POST" });
      if (!response.ok && response.status !== 401) throw new Error("Sign-out failed. Try again.");
      window.google?.accounts?.id.disableAutoSelect();
      window.location.replace("/login");
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <header className="store-header">Sample Store</header>
      <main>
        <section aria-labelledby="account-heading" className="account">
          <h1 id="account-heading">{accountPage ? "Your store account" : "Customer sign-in"}</h1>
          {loading ? <p role="status">Checking your session…</p> : customer ? (
            <>
              <div className="profile">
                {customer.picture && <img src={customer.picture} referrerPolicy="no-referrer" alt="" />}
                <div><strong>{customer.name}</strong><div>{customer.email}</div></div>
              </div>
              <p>Signed in with Google</p>
              <button type="button" onClick={signOut} disabled={busy}>
                {busy ? "Signing out…" : "Sign out"}
              </button>
            </>
          ) : !accountPage && (
            <>
              <p>Sign in with your Google account to access your store account.</p>
              {clientId ? (
                <div hidden={busy}><GoogleButton onCredential={signIn} onError={setError} /></div>
              ) : (
                <p role="status">Google sign-in is waiting for a client ID.</p>
              )}
              {busy && <p role="status">Signing in…</p>}
            </>
          )}
          {error && <p role="alert">{error}</p>}
        </section>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")).render(<App />);
