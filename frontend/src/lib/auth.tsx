import React, { createContext, useContext, useEffect, useState } from 'react'
import {
  createUserWithEmailAndPassword,
  onIdTokenChanged,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  updateProfile,
  type User,
} from 'firebase/auth'
import {
  getFirebaseAuth,
  getFirebaseEmulatorUrl,
  googleProvider,
  hasProductionFirebaseConfig,
} from './firebase'
import { generateDeviceId, getDeviceId, setDeviceIdStorage } from './device'
import { checkBackendHealth, isJwtExpired, startDeviceSession } from './api'
import { clearAllQueryCaches } from './queryCache'

export interface WorkspaceUser {
  uid: string
  email: string
  displayName: string
  mode: 'firebase' | 'emulator' | 'dev' | 'demo'
  idToken: string
}

interface StoredLocalAccount {
  uid: string
  email: string
  displayName: string
  password?: string
}

interface AuthContextValue {
  user: WorkspaceUser | null
  loading: boolean
  backendOnline: boolean
  deviceId: string
  error: string | null
  refreshBackendHealth: () => Promise<boolean>
  updateDeviceId: (newDeviceId: string) => string
  rotateDeviceId: () => string
  signInWithGoogle: () => Promise<void>
  signInWithEmail: (email: string, password: string) => Promise<void>
  signUpWithEmail: (
    displayName: string,
    email: string,
    password: string,
  ) => Promise<void>
  signInWithEmulatorAccount: (email: string, displayName: string) => Promise<void>
  signInWithLocalDev: (
    email: string,
    displayName?: string,
    customUid?: string,
  ) => Promise<void>
  enterDemoWorkspace: () => void
  signOutWorkspace: () => Promise<void>
  clearError: () => void
}

const DEMO_SESSION_KEY = 'kc_workspace_session'
const LOCAL_ACCOUNTS_KEY = 'kc_local_accounts'

function formatDisplayNameFromEmail(email: string): string {
  const localPart = email.split('@')[0] || 'Workspace Member'
  return localPart
    .split(/[._-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

function buildLocalDevUser(
  email: string,
  displayName?: string,
  customUid?: string,
): WorkspaceUser {
  const cleanEmail = email.trim() || 'niranjan@cosmograph.local'
  const cleanName = (
    displayName ||
    formatDisplayNameFromEmail(cleanEmail) ||
    'Workspace Member'
  ).trim()
  const uid = (
    customUid || `dev_${cleanEmail.toLowerCase().replace(/[^a-z0-9]/g, '_')}`
  ).trim()
  return {
    uid,
    email: cleanEmail,
    displayName: cleanName,
    mode: 'dev',
    idToken: `dev:${uid}:${cleanEmail}:${cleanName}`,
  }
}

function readLocalAccounts(): Record<string, StoredLocalAccount> {
  try {
    const raw = window.localStorage.getItem(LOCAL_ACCOUNTS_KEY)
    if (!raw) return {}
    return JSON.parse(raw) as Record<string, StoredLocalAccount>
  } catch {
    return {}
  }
}

function writeLocalAccounts(accounts: Record<string, StoredLocalAccount>): void {
  try {
    window.localStorage.setItem(LOCAL_ACCOUNTS_KEY, JSON.stringify(accounts))
  } catch {
    // ignore storage errors
  }
}

function isNetworkRequestFailed(err: unknown): boolean {
  return (
    err instanceof Error &&
    (err.message.includes('auth/network-request-failed') ||
      err.message.includes('Failed to fetch'))
  )
}

function formatFirebaseAuthError(err: unknown, fallback: string): string {
  if (!(err instanceof Error)) return fallback
  const msg = err.message || ''
  if (
    msg.includes('auth/invalid-credential') ||
    msg.includes('auth/wrong-password')
  ) {
    return 'Incorrect email or password. Please try again.'
  }
  if (msg.includes('auth/user-not-found')) {
    return 'No account found with this email. Create an account first.'
  }
  if (msg.includes('auth/email-already-in-use')) {
    return 'An account with this email already exists. Try signing in instead.'
  }
  if (msg.includes('auth/weak-password')) {
    return 'Password should be at least 6 characters long.'
  }
  if (msg.includes('auth/invalid-email')) {
    return 'Please enter a valid email address.'
  }
  if (msg.includes('auth/popup-closed-by-user')) {
    return 'Google sign-in popup was closed before completing.'
  }
  if (msg.includes('auth/popup-blocked')) {
    return 'Sign-in popup was blocked by the browser. Please allow popups for this site.'
  }
  if (msg.includes('auth/network-request-failed')) {
    return `Cannot reach Firebase Auth Emulator at ${getFirebaseEmulatorUrl()}. Ensure the firebase-auth container is running on port 9099.`
  }
  return msg || fallback
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({
  children,
}: {
  children: React.ReactNode
}): React.ReactElement {
  const [user, setUser] = useState<WorkspaceUser | null>(() => {
    try {
      const saved = window.localStorage.getItem(DEMO_SESSION_KEY)
      if (!saved) return null
      const parsed = JSON.parse(saved) as WorkspaceUser
      if (parsed.mode === 'demo' && !parsed.idToken.startsWith('dev:')) {
        return buildLocalDevUser(parsed.email, parsed.displayName, parsed.uid)
      }
      // Do not hydrate an expired Firebase JWT from localStorage; wait for onIdTokenChanged to mint a fresh one.
      if (
        (parsed.mode === 'firebase' || parsed.mode === 'emulator') &&
        isJwtExpired(parsed.idToken)
      ) {
        return null
      }
      return parsed
    } catch {
      return null
    }
  })
  const [loading, setLoading] = useState<boolean>(true)
  const [backendOnline, setBackendOnline] = useState<boolean>(false)
  const [error, setError] = useState<string | null>(null)
  const [deviceId, setDeviceId] = useState<string>(() => getDeviceId())

  const refreshBackendHealth = async (): Promise<boolean> => {
    const online = await checkBackendHealth()
    setBackendOnline(online)
    return online
  }

  const updateDeviceId = (newDeviceId: string): string => {
    const stored = setDeviceIdStorage(newDeviceId)
    setDeviceId(stored)
    return stored
  }

  const rotateDeviceId = (): string => {
    const next = setDeviceIdStorage(generateDeviceId())
    setDeviceId(next)
    return next
  }

  useEffect(() => {
    void refreshBackendHealth()

    let mounted = true
    const auth = getFirebaseAuth()

    const syncFirebaseUser = async (
      fbUser: User,
      forceRefresh = false,
    ): Promise<void> => {
      try {
        let token = await fbUser.getIdToken(forceRefresh)
        if (!forceRefresh && isJwtExpired(token)) {
          token = await fbUser.getIdToken(true)
        }
        if (!mounted) return
        const nextUser: WorkspaceUser = {
          uid: fbUser.uid,
          email: fbUser.email || 'engineer@cosmograph.local',
          displayName:
            fbUser.displayName ||
            formatDisplayNameFromEmail(fbUser.email || 'Project Engineer'),
          mode: hasProductionFirebaseConfig() ? 'firebase' : 'emulator',
          idToken: token,
        }
        setUser((prev) =>
          prev &&
          prev.uid === nextUser.uid &&
          prev.email === nextUser.email &&
          prev.displayName === nextUser.displayName &&
          prev.mode === nextUser.mode &&
          prev.idToken === nextUser.idToken
            ? prev
            : nextUser,
        )
        window.localStorage.setItem(
          DEMO_SESSION_KEY,
          JSON.stringify(nextUser),
        )
      } catch {
        // ignore token refresh error if offline / emulator stopped
      }
    }

    const unsubscribe = onIdTokenChanged(auth, async (fbUser: User | null) => {
      if (!mounted) return
      if (fbUser) {
        await syncFirebaseUser(fbUser)
      }
      if (mounted) {
        setLoading(false)
      }
    })

    // Firebase ID tokens expire after 1 hour; proactively refresh every 45m and on tab focus.
    const refreshIfSignedIn = (): void => {
      const current = auth.currentUser
      if (current) {
        void syncFirebaseUser(current, true)
      }
    }
    const refreshTimer = window.setInterval(refreshIfSignedIn, 45 * 60 * 1000)
    const handleVisibility = (): void => {
      if (document.visibilityState === 'visible') {
        const current = auth.currentUser
        if (current) {
          void syncFirebaseUser(current, false)
        }
      }
    }
    document.addEventListener('visibilitychange', handleVisibility)

    return () => {
      mounted = false
      unsubscribe()
      window.clearInterval(refreshTimer)
      document.removeEventListener('visibilitychange', handleVisibility)
    }
  }, [])

  const signInWithGoogle = async (): Promise<void> => {
    setError(null)
    try {
      const auth = getFirebaseAuth()
      const cred = await signInWithPopup(auth, googleProvider)
      const token = await cred.user.getIdToken()
      const online = await refreshBackendHealth()
      if (online) {
        await startDeviceSession(token, deviceId)
      }
      const nextUser: WorkspaceUser = {
        uid: cred.user.uid,
        email: cred.user.email || 'user@cosmograph.dev',
        displayName:
          cred.user.displayName ||
          formatDisplayNameFromEmail(cred.user.email || 'Workspace Member'),
        mode: hasProductionFirebaseConfig() ? 'firebase' : 'emulator',
        idToken: token,
      }
      setUser(nextUser)
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(nextUser))
    } catch (err) {
      const message = formatFirebaseAuthError(
        err,
        'Google sign-in failed. Ensure the Firebase Auth Emulator is running on 127.0.0.1:9099.',
      )
      setError(message)
      throw err
    }
  }

  const signInWithEmail = async (
    email: string,
    password: string,
  ): Promise<void> => {
    setError(null)
    const cleanEmail = email.trim().toLowerCase()
    if (!cleanEmail) {
      const msg = 'Please enter your email address.'
      setError(msg)
      throw new Error(msg)
    }
    if (!password) {
      const msg = 'Please enter your password.'
      setError(msg)
      throw new Error(msg)
    }

    try {
      const auth = getFirebaseAuth()
      const cred = await signInWithEmailAndPassword(auth, cleanEmail, password)
      const token = await cred.user.getIdToken()
      const online = await refreshBackendHealth()
      if (online) {
        await startDeviceSession(token, deviceId)
      }
      const nextUser: WorkspaceUser = {
        uid: cred.user.uid,
        email: cred.user.email || cleanEmail,
        displayName:
          cred.user.displayName || formatDisplayNameFromEmail(cleanEmail),
        mode: hasProductionFirebaseConfig() ? 'firebase' : 'emulator',
        idToken: token,
      }
      setUser(nextUser)
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(nextUser))
      return
    } catch (err) {
      if (!hasProductionFirebaseConfig() && isNetworkRequestFailed(err)) {
        // Fallback to local dev account store if the emulator container is not running
        const accounts = readLocalAccounts()
        const existing = accounts[cleanEmail]
        if (existing && existing.password && existing.password !== password) {
          const msg = 'Incorrect email or password. Please try again.'
          setError(msg)
          throw new Error(msg)
        }
        const displayName =
          existing?.displayName || formatDisplayNameFromEmail(cleanEmail)
        const uid = existing?.uid
        if (!existing) {
          const created = buildLocalDevUser(cleanEmail, displayName)
          accounts[cleanEmail] = {
            uid: created.uid,
            email: cleanEmail,
            displayName: created.displayName,
            password,
          }
          writeLocalAccounts(accounts)
        }
        await signInWithLocalDev(cleanEmail, displayName, uid)
        return
      }
      const message = formatFirebaseAuthError(err, 'Sign-in failed.')
      setError(message)
      throw err
    }
  }

  const signUpWithEmail = async (
    displayName: string,
    email: string,
    password: string,
  ): Promise<void> => {
    setError(null)
    const cleanName = displayName.trim()
    const cleanEmail = email.trim().toLowerCase()

    if (!cleanName) {
      const msg = 'Please enter your name.'
      setError(msg)
      throw new Error(msg)
    }
    if (!cleanEmail) {
      const msg = 'Please enter a valid email address.'
      setError(msg)
      throw new Error(msg)
    }
    if (password.length < 6) {
      const msg = 'Password must be at least 6 characters long.'
      setError(msg)
      throw new Error(msg)
    }

    try {
      const auth = getFirebaseAuth()
      const cred = await createUserWithEmailAndPassword(
        auth,
        cleanEmail,
        password,
      )
      await updateProfile(cred.user, { displayName: cleanName })
      const token = await cred.user.getIdToken(true)
      const online = await refreshBackendHealth()
      if (online) {
        await startDeviceSession(token, deviceId)
      }
      const nextUser: WorkspaceUser = {
        uid: cred.user.uid,
        email: cred.user.email || cleanEmail,
        displayName: cleanName,
        mode: hasProductionFirebaseConfig() ? 'firebase' : 'emulator',
        idToken: token,
      }
      setUser(nextUser)
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(nextUser))
      return
    } catch (err) {
      if (!hasProductionFirebaseConfig() && isNetworkRequestFailed(err)) {
        // Fallback to local dev account store if the emulator container is not running
        const accounts = readLocalAccounts()
        if (accounts[cleanEmail]?.password) {
          const msg =
            'An account with this email already exists. Try signing in instead.'
          setError(msg)
          throw new Error(msg)
        }
        const nextUser = buildLocalDevUser(cleanEmail, cleanName)
        accounts[cleanEmail] = {
          uid: nextUser.uid,
          email: cleanEmail,
          displayName: cleanName,
          password,
        }
        writeLocalAccounts(accounts)
        await signInWithLocalDev(cleanEmail, cleanName, nextUser.uid)
        return
      }
      const message = formatFirebaseAuthError(err, 'Could not create account.')
      setError(message)
      throw err
    }
  }

  const signInWithEmulatorAccount = async (
    email: string,
    displayName: string,
  ): Promise<void> => {
    setError(null)
    const emulatorHost = getFirebaseEmulatorUrl()
    try {
      const signUpRes = await fetch(
        `${emulatorHost}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=fake-api-key`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: email.trim(),
            password: 'emulator-password-123',
            displayName: displayName.trim(),
            returnSecureToken: true,
          }),
        },
      )

      let idToken = ''
      let localId = ''

      if (signUpRes.ok) {
        const data = (await signUpRes.json()) as {
          idToken: string
          localId: string
        }
        idToken = data.idToken
        localId = data.localId
      } else {
        const signInRes = await fetch(
          `${emulatorHost}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=fake-api-key`,
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              email: email.trim(),
              password: 'emulator-password-123',
              returnSecureToken: true,
            }),
          },
        )
        if (!signInRes.ok) {
          throw new Error(
            `Firebase Auth Emulator at ${emulatorHost} is unreachable. Start docker compose or use Email Sign-In.`,
          )
        }
        const data = (await signInRes.json()) as {
          idToken: string
          localId: string
        }
        idToken = data.idToken
        localId = data.localId
      }

      const online = await refreshBackendHealth()
      if (online) {
        await startDeviceSession(idToken, deviceId)
      }

      const nextUser: WorkspaceUser = {
        uid: localId || 'emu_user_01',
        email: email.trim(),
        displayName: displayName.trim() || 'Local Emulator Engineer',
        mode: 'emulator',
        idToken,
      }
      setUser(nextUser)
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(nextUser))
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : 'Could not connect to Firebase Auth Emulator.'
      setError(message)
      throw err
    }
  }

  const signInWithLocalDev = async (
    email: string,
    displayName?: string,
    customUid?: string,
  ): Promise<void> => {
    setError(null)
    const nextUser = buildLocalDevUser(email, displayName, customUid)
    setUser(nextUser)
    try {
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(nextUser))
    } catch {
      // ignore storage errors
    }
    const online = await refreshBackendHealth()
    if (online) {
      try {
        await startDeviceSession(nextUser.idToken, deviceId)
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'POST /session/start failed'
        setError(message)
        throw err
      }
    }
  }

  const enterDemoWorkspace = (): void => {
    setError(null)
    const devUser = buildLocalDevUser(
      'niranjan@cosmograph.local',
      'Niranjan Gadgil',
      'dev_user_1',
    )
    setUser(devUser)
    try {
      window.localStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(devUser))
    } catch {
      // ignore storage errors
    }
    void refreshBackendHealth().then((online) => {
      if (online) {
        void startDeviceSession(devUser.idToken, deviceId).catch((err) => {
          setError(err instanceof Error ? err.message : 'Session start failed')
        })
      }
    })
  }

  const signOutWorkspace = async (): Promise<void> => {
    try {
      const auth = getFirebaseAuth()
      await signOut(auth)
    } catch {
      // ignore signOut error if emulator is offline
    }
    clearAllQueryCaches()
    setUser(null)
    try {
      window.localStorage.removeItem(DEMO_SESSION_KEY)
    } catch {
      // ignore
    }
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        backendOnline,
        deviceId,
        error,
        refreshBackendHealth,
        updateDeviceId,
        rotateDeviceId,
        signInWithGoogle,
        signInWithEmail,
        signUpWithEmail,
        signInWithEmulatorAccount,
        signInWithLocalDev,
        enterDemoWorkspace,
        signOutWorkspace,
        clearError: () => setError(null),
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider')
  }
  return ctx
}
