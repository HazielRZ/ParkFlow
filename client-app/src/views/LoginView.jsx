import React, { useState } from "react";
import { login } from "../services/authService.js";

export function LoginView({ onAuthenticated }) {
  const [correo, setCorreo] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const session = await login(correo, password);
      onAuthenticated(session);
    } catch (loginError) {
      setError(loginError.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="pf-auth-view">
      <form className="pf-auth-card" onSubmit={submit}>
        <span className="pf-brand-badge">P</span>
        <h1>ParkFlow</h1>
        <p>Acceso institucional</p>
        <label>
          Correo institucional
          <input
            type="email"
            value={correo}
            onChange={(event) => setCorreo(event.target.value)}
            placeholder="usuario@morelia.tecnm.mx"
            required
          />
        </label>
        <label>
          Contraseña
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        {error && <p className="pf-calibration-error" role="alert">{error}</p>}
        <button type="submit" disabled={loading}>
          {loading ? "Ingresando..." : "Iniciar sesión"}
        </button>
      </form>
    </main>
  );
}
