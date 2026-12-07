# Storefront customer Google sign-in POC

This local sample store lets a shopper sign in with Google, open their store account, refresh the page, and sign out. Each storefront owns its customer accounts. The demo runs independently of Savannah, Vibe Coder, and checkout.

## Run locally

1. In Google Cloud, create or select a Web OAuth client. Register both `http://localhost` and `http://localhost:5173` as authorized JavaScript origins. Add your test account if required by the project's audience settings. The popup uses a JavaScript callback. [Google setup guide](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid)
2. In both `frontend` and `backend`, copy `.env.example` to `.env`. Paste the same Web client ID into both files. Use Python 3.12 and Node 20.19+ or 22.12+.
3. Start the API in one terminal.

   ```sh
   cd backend
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -m uvicorn app:app --env-file .env
   ```

4. Start the website in a second terminal.

   ```sh
   cd frontend
   npm install
   npm run dev
   ```

5. Open [the store login page](http://localhost:5173/login). Click **Continue with Google**, check the account details, refresh the page, and sign out. Sign back in with the same account to check the returning-customer flow.

## Read and verify the code in order

| Plan phase | Where to read | What to check |
| --- | --- | --- |
| 1. Project setup | `frontend/vite.config.js`, `backend/app.py` | Vite serves the React login page on port 5173. Open `http://localhost:8000/api/health` to check the FastAPI backend. |
| 2. Google Cloud setup | Both environment examples, then `GoogleButton` in `frontend/src/src.jsx` | Both settings use the same Web Client ID. `initialize` configures Google Identity Services and `renderButton` displays Google's button. |
| 3. Database | `Customer` and `CustomerSession` in `backend/app.py` | SQLAlchemy creates two tables in SQLite. Customer records use Google's stable account ID (`sub`). Session records hold the customer ID, hashed cookie token, creation time, expiry, and revocation time. |
| 4. Backend authentication | `google_login`, `current_customer`, and `logout` in `backend/app.py` | Login verifies the Google proof, creates or updates the customer, and returns a cookie. The profile route checks the cookie. Logout revokes the corresponding session and clears the cookie. |
| 5. Frontend integration | `signIn`, `getCustomer`, and `signOut` in `frontend/src/src.jsx` | The Google callback hands a credential to React. React sends it to FastAPI and loads My Account using the profile response. Reloading the browser runs the profile check again. |
| 6. Testing | `backend/test_app.py` and the browser's Network tab | Check the request order below, repeat login with the same account, and run the API tests. |

**OAuth and OpenID Connect.** OAuth 2.0 is a framework for granting an app access to resources. OpenID Connect builds on OAuth 2.0 to answer who signed in. Google Identity Services gives this demo an ID token with basic identity details. The Client ID identifies the storefront. The ID token is Google's signed, short-lived proof about the shopper. The storefront's session cookie is created separately after verification.

**Trace one browser run.**

1. Open the Network tab and load the sign-in screen. `GET /api/auth/me` returns `401` before you sign in.
2. Click **Continue with Google**. The JavaScript callback receives a credential. `POST /api/auth/google` returns `204` and sets the HTTP-only cookie. The backend checks Google's signature, issuer, audience (the Client ID), expiration, and verified email flag before issuing the cookie.
3. Watch `GET /api/auth/me` return `200` with the shopper's profile as React opens `/account`. Refresh the page and check that it still returns `200`. The browser sends the existing cookie and the backend looks up its session.
4. Click **Sign out**. `POST /api/auth/logout` returns `204`. Reopen `/account` and check that `/api/auth/me` returns `401` and React returns you to `/login`.

The demo uses the plan's database-backed session option. A random cookie token identifies the session and only its hash is stored, so this option requires no session-signing secret. FastAPI allows credentialed browser requests from the configured frontend origin and checks that origin again on login and logout to prevent cross-site requests. The cookie is secure when the storefront uses HTTPS. Sessions expire after one hour.

For use in a generated store, Google sign-in would plug into that store's existing customer account and session flow. That integration needs an explicit account-linking policy for existing customers, and public storefronts need HTTPS and their own authorized Google origins.

## Checks

From `backend`, run `.venv/bin/python -m pip install httpx` and `.venv/bin/python -m unittest -v` for the API checks. They use test credentials at the Google verifier boundary and exercise the actual session and database paths. From `frontend`, run `npm run build` to check the frontend build. Use the browser steps above for live Google sign-in.
