/**
 * Punto de entrada móvil/PWA de ParkFlow (/client-app — PF-19).
 * Licencia: PolyForm Noncommercial License 1.0.0
 */

import React from "react";
import { createRoot } from "react-dom/client";
import { DashboardView } from "./views/DashboardView.jsx";
import { LoginView } from "./views/LoginView.jsx";
import { CalibrationView } from "./views/CalibrationView.jsx";
import { clearSession, readSession } from "./services/authService.js";
import "./tokens.css";
import "./styles.css";

function registerServiceWorker() {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) {
    return;
  }
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Fallo silencioso en entornos de desarrollo sin HTTPS
    });
  });
}

const container = document.getElementById("root");
if (container) {
  const root = createRoot(container);
  function RootApp() {
    const [session, setSession] = React.useState(() => readSession());
    const [route, setRoute] = React.useState(() => window.location.hash);

    React.useEffect(() => {
      const updateRoute = () => setRoute(window.location.hash);
      window.addEventListener("hashchange", updateRoute);
      return () => window.removeEventListener("hashchange", updateRoute);
    }, []);

    if (!session) {
      return <LoginView onAuthenticated={setSession} />;
    }

    if (route === "#calibration") {
      if (session.rol !== "Administrador") {
        window.location.hash = "";
        return null;
      }
      return (
        <CalibrationView
          parkingLotId="ITM-CAMPUS1-EST-NORTE"
          session={session}
          onBack={() => { window.location.hash = ""; }}
        />
      );
    }

    return <DashboardView authenticatedSession={session} />;
  }

  root.render(<React.StrictMode><RootApp /></React.StrictMode>);
}

registerServiceWorker();
