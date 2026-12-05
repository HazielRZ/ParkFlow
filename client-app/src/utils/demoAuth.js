/**
 * Utilidades puras de autenticación institucional y matriz RBAC (RNF-02 / PF-16).
 * Alineado con `/api-backend/src/models/usuario.py` para degradación transparente en Modo Demo.
 * Sin dependencias de DOM.
 * Licencia: PolyForm Noncommercial License 1.0.0
 */

export const INSTITUTIONAL_DOMAIN = "@morelia.tecnm.mx";

export const DEMO_USERS = [
  {
    correo: "admin@morelia.tecnm.mx",
    password: "Admin123*",
    rol: "Administrador",
    label: "Admin / PO",
  },
  {
    correo: "vigilancia@morelia.tecnm.mx",
    password: "Vigila123*",
    rol: "Vigilancia",
    label: "Vigilancia",
  },
  {
    correo: "estudiante@morelia.tecnm.mx",
    password: "Estudiante123*",
    rol: "Estudiante",
    label: "Estudiante",
  },
];

export const RBAC_MATRIX = [
  {
    recurso: "Consulta de aforo y croquis (RF-01)",
    endpoint: "GET /api/aforo · WS /ws/parking-states",
    Administrador: true,
    Vigilancia: true,
    Estudiante: true,
  },
  {
    recurso: "Analítica y exportación PDF/CSV (RF-05)",
    endpoint: "GET /api/reportes/analitica · /exportar/*",
    Administrador: true,
    Vigilancia: true,
    Estudiante: false,
  },
  {
    recurso: "Sobrescritura manual, lock y registro (RF-03)",
    endpoint: "POST /api/accesos/sobrescritura-manual",
    Administrador: true,
    Vigilancia: true,
    Estudiante: false,
  },
  {
    recurso: "Calibración de polígonos y hot-reload (RF-06)",
    endpoint: "GET/PUT /api/calibracion/poligonos",
    Administrador: true,
    Vigilancia: false,
    Estudiante: false,
  },
  {
    recurso: "Calibración de umbrales IoU por cajón (PF-16)",
    endpoint: "POST /api/calibracion/cajones",
    Administrador: true,
    Vigilancia: false,
    Estudiante: false,
  },
];

/**
 * Valida que el correo tenga formato básico y pertenezca al dominio institucional `@morelia.tecnm.mx`.
 */
export function isInstitutionalEmail(email) {
  if (typeof email !== "string") {
    return false;
  }
  const normalized = email.trim().toLowerCase();
  const atIdx = normalized.indexOf("@");
  if (atIdx <= 0) {
    return false;
  }
  return normalized.endsWith(INSTITUTIONAL_DOMAIN) && normalized.indexOf(" ") === -1;
}

/**
 * Autentica un usuario contra el catálogo institucional demo (espejo de backend).
 * Retorna 422 si el dominio no es `@morelia.tecnm.mx` y 401 si credenciales inválidas.
 */
export function authenticateDemoUser(email, password) {
  const normalized = typeof email === "string" ? email.trim().toLowerCase() : "";
  if (!isInstitutionalEmail(normalized)) {
    return {
      ok: false,
      status: 422,
      error: `Dominio no institucional: solo se permiten cuentas ${INSTITUTIONAL_DOMAIN}.`,
    };
  }

  const matched = DEMO_USERS.find(
    (user) => user.correo.toLowerCase() === normalized && user.password === password
  );

  if (!matched) {
    return {
      ok: false,
      status: 401,
      error: "Correo o contraseña incorrectos.",
    };
  }

  return {
    ok: true,
    status: 200,
    user: {
      correo: matched.correo,
      rol: matched.rol,
      access_token: `demo-jwt-${matched.rol.toLowerCase()}`,
      mode: "demo",
    },
  };
}

/**
 * RF-03: Solo Administrador y Vigilancia pueden operar sobrescritura manual y registro de accesos.
 */
export function canAccessManualOverride(rol) {
  return rol === "Administrador" || rol === "Vigilancia";
}

/**
 * RF-05: Solo Administrador y Vigilancia pueden consultar y exportar reportes analíticos.
 */
export function canAccessAnalyticsReports(rol) {
  return rol === "Administrador" || rol === "Vigilancia";
}

/**
 * RF-06: Exclusivo del rol Administrador (Product Owner opera bajo este rol).
 */
export function canAccessPolygonCalibration(rol) {
  return rol === "Administrador";
}
