const API_BASE_URL = (import.meta.env.VITE_BACKEND_URL || "http://localhost:8000").replace(/\/$/, "");
const SESSION_KEY = "parkflow.auth";

export function readSession() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION_KEY) || "null");
  } catch {
    return null;
  }
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

export async function login(correo, password) {
  const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ correo, password }),
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.detail || "No se pudo iniciar sesión");
  }
  const session = {
    accessToken: payload.access_token,
    correo: payload.correo,
    rol: payload.rol,
  };
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
  return session;
}

export function authHeaders(session) {
  return session?.accessToken
    ? { Authorization: `Bearer ${session.accessToken}` }
    : {};
}
