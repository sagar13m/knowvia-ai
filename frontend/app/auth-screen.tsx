"use client";

import { useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Alert, Box, Button, CircularProgress, Divider, IconButton,
  InputAdornment, Stack, TextField, Typography,
} from "@mui/material";
import {
  ArrowBackRounded, ArrowForwardRounded, AutoAwesomeRounded, DescriptionOutlined,
  LockOutlined, MailOutlineRounded, Visibility, VisibilityOff,
} from "@mui/icons-material";
import {
  signIn, signUp, confirmSignUp, resendSignUpCode,
  resetPassword, confirmResetPassword, confirmSignIn,
} from "aws-amplify/auth";
import type { SignInOutput } from "aws-amplify/auth";
import { useAuth } from "./providers";

type Mode = "login" | "register" | "verify" | "forgot" | "reset" | "newPassword" | "mfa";
const headings: Record<Mode, { title: string; description: string; action: string }> = {
  login: { title: "Welcome back", description: "Sign in to your knowledge workspace.", action: "Sign in" },
  register: { title: "Create your account", description: "Start building your personal knowledge workspace.", action: "Create account" },
  verify: { title: "Verify your email", description: "Enter the confirmation code sent to your email address.", action: "Verify email" },
  forgot: { title: "Forgot your password?", description: "Enter your account email to request a reset code.", action: "Send reset code" },
  reset: { title: "Reset your password", description: "Enter the reset code and choose a new password.", action: "Reset password" },
  newPassword: { title: "Set a permanent password", description: "Your temporary password must be replaced before you can sign in.", action: "Set password & sign in" },
  mfa: { title: "Verify your sign-in", description: "Enter your authentication code to continue.", action: "Verify & sign in" },
};

function friendlyError(error: unknown) {
  if (!(error instanceof Error)) return "Something went wrong. Please try again.";
  switch (error.name) {
    case "NotAuthorizedException":
    case "UserNotFoundException": return "Unable to sign in or verify the account. Check your details and try again.";
    case "CodeMismatchException": return "That code is incorrect. Please check the code and try again.";
    case "ExpiredCodeException": return "The code has expired. Request a new one.";
    case "InvalidPasswordException": return "The password does not meet your account password policy.";
    case "UsernameExistsException": return "Unable to create this account. Try signing in or resetting your password.";
    case "TooManyRequestsException":
    case "LimitExceededException": return "Too many attempts. Please wait and try again.";
    default: return error.message || "Something went wrong. Please try again.";
  }
}

export default function AuthScreen() {
  const auth = useAuth();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [code, setCode] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [mfaDescription, setMfaDescription] = useState("");
  const busyRef = useRef(false);

  const fields = headings[mode];
  const emailEditable = ["login", "register", "forgot"].includes(mode);
  const needsPassword = ["login", "register", "reset", "newPassword"].includes(mode);
  const needsConfirmation = ["register", "reset", "newPassword"].includes(mode);
  const needsCode = ["verify", "reset", "mfa"].includes(mode);
  const disabled = busy || Boolean(auth.configurationError);

  function changeMode(next: Mode) {
    setMode(next);
    setPassword("");
    setConfirmPassword("");
    setCode("");
    setVisible(false);
    setError(null);
    setNotice(null);
  }

  async function beginReset(username: string) {
    const result = await resetPassword({ username });
    if (result.nextStep.resetPasswordStep === "CONFIRM_RESET_PASSWORD_WITH_CODE") {
      changeMode("reset");
      setNotice("If the account can be recovered, a reset code will be delivered to its verified contact.");
    } else {
      changeMode("login");
      setNotice("You can now sign in.");
    }
  }

  async function handleSignInResult(result: SignInOutput, username: string) {
    if (result.isSignedIn) {
      setPassword("");
      setConfirmPassword("");
      setCode("");
      await auth.refreshSession();
      return;
    }
    switch (result.nextStep.signInStep) {
      case "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED":
        changeMode("newPassword");
        if (result.nextStep.missingAttributes?.length) {
          setError("Your account also needs required profile attributes. Ask the administrator to complete those attributes in Cognito before retrying.");
        }
        return;
      case "CONFIRM_SIGN_UP":
        changeMode("verify");
        setNotice("Verify your account first. Use Resend code if necessary.");
        return;
      case "RESET_PASSWORD":
        await beginReset(username);
        return;
      case "CONFIRM_SIGN_IN_WITH_SMS_CODE":
      case "CONFIRM_SIGN_IN_WITH_EMAIL_CODE":
      case "CONFIRM_SIGN_IN_WITH_TOTP_CODE":
        setMfaDescription(result.nextStep.signInStep === "CONFIRM_SIGN_IN_WITH_TOTP_CODE"
          ? "Enter the code from your authenticator app."
          : "Enter the code sent to your registered contact.");
        changeMode("mfa");
        return;
      default:
        setError("This account requires an additional Cognito authentication step not supported by this page. Contact your administrator.");
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busyRef.current || auth.configurationError) return;
    const username = email.trim();
    if (!username) { setError("Enter your email address."); return; }
    if (needsConfirmation && password !== confirmPassword) { setError("Passwords do not match."); return; }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      switch (mode) {
        case "login": {
          const result = await signIn({ username, password, options: { authFlowType: "USER_SRP_AUTH" } });
          await handleSignInResult(result, username);
          break;
        }
        case "register": {
          const result = await signUp({ username, password, options: { userAttributes: { email: username } } });
          if (result.isSignUpComplete) {
            changeMode("login");
            setNotice("Your account is ready. Sign in to continue.");
          } else if (result.nextStep.signUpStep === "CONFIRM_SIGN_UP") {
            changeMode("verify");
            setNotice("Check your email for the verification code.");
          } else {
            setError("Registration requires an additional step. Contact your administrator.");
          }
          break;
        }
        case "verify": {
          const result = await confirmSignUp({ username, confirmationCode: code.trim() });
          if (!result.isSignUpComplete) throw new Error("Email verification is incomplete.");
          changeMode("login");
          setNotice("Your email has been verified. Sign in to continue.");
          break;
        }
        case "forgot":
          await beginReset(username);
          break;
        case "reset":
          await confirmResetPassword({ username, confirmationCode: code.trim(), newPassword: password });
          changeMode("login");
          setNotice("Your password has been reset. Sign in with your new password.");
          break;
        case "newPassword":
        case "mfa": {
          const result = await confirmSignIn({ challengeResponse: mode === "newPassword" ? password : code.trim() });
          await handleSignInResult(result, username);
          break;
        }
      }
    } catch (err) {
      if (err instanceof Error && err.name === "UserAlreadyAuthenticatedException") {
        try { await auth.refreshSession(); }
        catch { setError("An existing session could not be restored. Reload the page or close this tab and try again."); }
      } else setError(friendlyError(err));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function resend() {
    if (busyRef.current || auth.configurationError) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "verify") {
        await resendSignUpCode({ username: email.trim() });
        setCode("");
        setNotice("A new verification code has been requested.");
      } else await beginReset(email.trim());
    } catch (err) { setError(friendlyError(err)); }
    finally { busyRef.current = false; setBusy(false); }
  }

  return (
    <Box sx={{ minHeight: "100dvh", display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(360px, 0.9fr) minmax(440px, 1.1fr)" }, bgcolor: "background.paper" }}>
      <Box sx={{ display: { xs: "none", md: "flex" }, flexDirection: "column", justifyContent: "space-between", bgcolor: "#202044", color: "#fff", px: { md: 5, lg: 8 }, py: 5 }}>
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Box sx={{ bgcolor: "#7775EA", borderRadius: 3, width: 44, height: 44, display: "grid", placeItems: "center" }}><AutoAwesomeRounded /></Box>
          <Typography variant="h5">Knowvia AI</Typography>
        </Stack>
        <Box sx={{ maxWidth: 480, py: 5 }}>
          <Box sx={{ width: 56, height: 56, border: "1px solid #8381BA", borderRadius: 3, display: "grid", placeItems: "center", color: "#D4D1FF", mb: 4 }}><DescriptionOutlined fontSize="large" /></Box>
          <Typography component="h2" sx={{ fontSize: { md: 36, lg: 48 }, letterSpacing: "-1.4px", lineHeight: 1.15, fontWeight: 700, mb: 3 }}>Your documents. A smarter way to understand them.</Typography>
          <Typography sx={{ color: "#CECEE3", fontSize: 17, lineHeight: 1.8 }}>Upload your files, ask questions in natural language, and explore answers with supporting sources in your own workspace.</Typography>
        </Box>
        <Typography variant="body2" color="#CECEE3">AI-powered document intelligence</Typography>
      </Box>
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", px: { xs: 3, sm: 5 }, py: { xs: 5, md: 6 } }}>
        <Box sx={{ width: "100%", maxWidth: 420 }}>
          <Stack direction="row" spacing={1.5} alignItems="center" sx={{ display: { xs: "flex", md: "none" }, mb: 4 }}>
            <Box sx={{ bgcolor: "primary.main", color: "#fff", borderRadius: 3, width: 42, height: 42, display: "grid", placeItems: "center" }}><AutoAwesomeRounded /></Box>
            <Typography variant="h5">Knowvia AI</Typography>
          </Stack>
          {mode !== "login" && <Button startIcon={<ArrowBackRounded />} onClick={() => changeMode("login")} disabled={busy} sx={{ mb: 2, px: 0 }}>Back to sign in</Button>}
          <Typography component="h1" variant="h4" sx={{ mb: 1 }}>{fields.title}</Typography>
          <Typography color="text.secondary" sx={{ mb: 4 }}>{mode === "mfa" && mfaDescription ? mfaDescription : fields.description}</Typography>
          <Box component="form" onSubmit={submit}>
            <Stack spacing={2.5}>
              {auth.configurationError && <Alert severity="error">{auth.configurationError}</Alert>}
              {error && <Alert severity="error">{error}</Alert>}
              {notice && <Alert severity="success">{notice}</Alert>}
              <TextField label="Email address" type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} disabled={!emailEditable || disabled} required fullWidth
                slotProps={{ input: { startAdornment: <InputAdornment position="start"><MailOutlineRounded fontSize="small" /></InputAdornment> } }} />
              {needsCode && <TextField label="Verification code" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} required disabled={disabled} fullWidth slotProps={{ htmlInput: { inputMode: "numeric" } }} />}
              {needsPassword && <TextField label={mode === "reset" || mode === "newPassword" ? "New password" : "Password"} type={visible ? "text" : "password"} autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={e => setPassword(e.target.value)} required disabled={disabled} fullWidth
                slotProps={{ input: { startAdornment: <InputAdornment position="start"><LockOutlined fontSize="small" /></InputAdornment>, endAdornment: <InputAdornment position="end"><IconButton aria-label={visible ? "Hide password" : "Show password"} onClick={() => setVisible(v => !v)} edge="end" disabled={disabled}>{visible ? <VisibilityOff /> : <Visibility />}</IconButton></InputAdornment> } }} />}
              {needsConfirmation && <TextField label="Confirm password" type={visible ? "text" : "password"} autoComplete="new-password" value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} required disabled={disabled} fullWidth />}
              {mode === "login" && <Box textAlign="right"><Button size="small" onClick={() => changeMode("forgot")} disabled={disabled} sx={{ p: 0 }}>Forgot password?</Button></Box>}
              <Button variant="contained" type="submit" disabled={disabled} size="large" fullWidth endIcon={busy ? <CircularProgress size={18} color="inherit" /> : <ArrowForwardRounded />} sx={{ minHeight: 50 }}>{busy ? "Please wait…" : fields.action}</Button>
              {(mode === "verify" || mode === "reset") && <Button onClick={() => void resend()} disabled={disabled}>Resend code</Button>}
            </Stack>
          </Box>
          {mode === "login" && <><Divider sx={{ my: 4 }} /><Stack direction="row" justifyContent="center" alignItems="center" flexWrap="wrap" spacing={0.5}><Typography variant="body2" color="text.secondary">New to Knowvia AI?</Typography><Button size="small" disabled={disabled} onClick={() => changeMode("register")}>Create an account</Button></Stack></>}
        </Box>
      </Box>
    </Box>
  );
}
