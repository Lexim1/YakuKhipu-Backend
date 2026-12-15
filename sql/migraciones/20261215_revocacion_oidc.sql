-- Aplicar como dueño de yakukhipu_final antes de desplegar el portal.
BEGIN;
ALTER TABLE seguridad.sesion ADD COLUMN oidc_issuer text, ADD COLUMN oidc_sid varchar(255);
ALTER TABLE seguridad.sesion ADD CONSTRAINT sesion_oidc_identificada
    CHECK ((oidc_issuer IS NULL) = (oidc_sid IS NULL));
CREATE INDEX sesion_oidc_activa ON seguridad.sesion (oidc_issuer, oidc_sid)
    WHERE revocada_en IS NULL AND oidc_sid IS NOT NULL;

-- Impide que un callback en curso recree una sesión SSO que ya recibió logout.
CREATE TABLE seguridad.salida_oidc (
    issuer text NOT NULL,
    sid varchar(255) NOT NULL,
    vence timestamptz NOT NULL DEFAULT now() + interval '30 minutes',
    PRIMARY KEY (issuer, sid)
);
CREATE INDEX salida_oidc_vence ON seguridad.salida_oidc (vence);
GRANT SELECT, INSERT ON seguridad.salida_oidc TO yakukhipu_final_api;
REVOKE ALL ON seguridad.salida_oidc FROM PUBLIC;
REVOKE SELECT ON seguridad.evento_acceso FROM yakukhipu_final_api;
COMMIT;
