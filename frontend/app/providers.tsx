"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Amplify } from "aws-amplify";
import { fetchAuthSession, signOut as amplifySignOut } from "aws-amplify/auth";
import { cognitoUserPoolsTokenProvider } from "aws-amplify/auth/cognito";
import { sessionStorage } from "aws-amplify/utils";

const userPoolId = process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID || "";
const userPoolClientId = process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID || "";

type Account = { sub: string; email: string; name: string };
type AuthState = {
  user: Account | null;
  isLoading: boolean;
  configurationError: string | null;
  refreshSession: () => Promise<void>;
  getAccessToken: (expectedSub: string) => Promise<string>;
  signOut: () => Promise<void>;
};
const AuthContext = createContext<AuthState | null>(null);
let configured = false;

function configureAuth() {
  if (configured) return;
  if (!userPoolId || !userPoolClientId) {
    throw new Error("Cognito configuration is missing. Check your environment variables and rebuild the frontend.");
  }
  Amplify.configure({ Auth: { Cognito: { userPoolId, userPoolClientId, loginWith: { email: true } } } });
  // The browser tab retains the session across page refreshes, not indefinitely.
  cognitoUserPoolsTokenProvider.setKeyValueStorage(sessionStorage);
  configured = true;
}

async function readAccount() {
  const { tokens } = await fetchAuthSession();
  if (!tokens?.accessToken) return null;
  const sub = tokens.accessToken.payload.sub;
  if (typeof sub !== "string" || !sub) throw new Error("Invalid Cognito session.");
  const profile = tokens.idToken?.payload;
  return {
    sub,
    email: typeof profile?.email === "string" ? profile.email : "",
    name: typeof profile?.name === "string" ? profile.name : "",
  };
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("Auth components must be inside Providers.");
  return value;
}

export default function Providers({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Account | null>(null);
  const [isLoading, setLoading] = useState(true);
  const [configurationError, setConfigurationError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function initialize() {
      try {
        configureAuth();
      } catch (error) {
        if (active) {
          setConfigurationError(error instanceof Error ? error.message : "Unable to configure Cognito.");
          setLoading(false);
        }
        return;
      }
      try {
        const account = await readAccount();
        if (active) setUser(account);
      } catch {
        // Do not grant access if a saved session cannot be restored.
        if (active) setUser(null);
      } finally {
        if (active) setLoading(false);
      }
    }
    void initialize();
    return () => { active = false; };
  }, []);

  const refreshSession = useCallback(async () => {
    const account = await readAccount();
    if (!account) throw new Error("Sign-in did not return a valid session. Please try again.");
    setUser(account);
  }, []);

  // Ask Amplify for a current access token before every protected API request.
  // It refreshes expired tokens when the refresh session is still valid.
  const getAccessToken = useCallback(async (expectedSub: string) => {
    const { tokens } = await fetchAuthSession();
    const accessToken = tokens?.accessToken;
    if (!accessToken || accessToken.payload.sub !== expectedSub) {
      setUser(current => current?.sub === expectedSub ? null : current);
      throw new Error("Your session has expired. Please sign in again.");
    }
    return accessToken.toString();
  }, []);

  const signOut = useCallback(async () => {
    await amplifySignOut();
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, isLoading, configurationError, refreshSession, getAccessToken, signOut }),
    [user, isLoading, configurationError, refreshSession, getAccessToken, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
