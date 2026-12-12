import { initializeApp, getApps, type FirebaseApp } from 'firebase/app'
import {
  getAuth,
  connectAuthEmulator,
  GoogleAuthProvider,
  type Auth,
} from 'firebase/auth'

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY || 'demo-local-api-key',
  authDomain:
    import.meta.env.VITE_FIREBASE_AUTH_DOMAIN || 'demo-local-app.firebaseapp.com',
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID || 'demo-local-app',
}

let cachedAuth: Auth | null = null
let emulatorConnected = false

export function hasProductionFirebaseConfig(): boolean {
  return Boolean(
    import.meta.env.VITE_FIREBASE_API_KEY &&
      import.meta.env.VITE_FIREBASE_API_KEY !== 'demo-local-api-key',
  )
}

export function getFirebaseEmulatorUrl(): string {
  const url = import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_URL
  if (url) {
    // A relative value (e.g. "/") means the emulator is reverse-proxied on the
    // page's own origin — used by `npm run share` so remote viewers can sign in.
    return url.startsWith('/') ? window.location.origin : url
  }
  const host =
    import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_HOST || '127.0.0.1:9099'
  return host.startsWith('http') ? host : `http://${host}`
}

export function getFirebaseAuth(): Auth {
  if (cachedAuth) {
    return cachedAuth
  }
  const app: FirebaseApp =
    getApps().length > 0 ? getApps()[0] : initializeApp(firebaseConfig)
  const auth = getAuth(app)

  if (!hasProductionFirebaseConfig() && !emulatorConnected) {
    try {
      connectAuthEmulator(auth, getFirebaseEmulatorUrl(), {
        disableWarnings: true,
      })
      emulatorConnected = true
    } catch {
      // Emulator already connected
    }
  }

  cachedAuth = auth
  return auth
}

export const googleProvider = new GoogleAuthProvider()
googleProvider.setCustomParameters({ prompt: 'select_account' })
