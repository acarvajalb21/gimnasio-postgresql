#!/bin/sh
# =============================================================================
# 01_gym_api_password.sh  -  Fija la contraseña del rol de conexión gym_api.
# Orden: 2 de 9 (después de 00_roles.sql). Solo lo ejecuta docker-entrypoint
# (initdb); los ejecutores de .sql lo ignoran, y eso es correcto porque la
# contraseña es un atributo global del clúster, no de la base.
#
# Lee la variable de entorno GYM_API_PASSWORD del contenedor de la base.
# La contraseña nunca aparece en la línea de comandos ni en los .sql:
# psql la toma del entorno con \getenv y la pasa como literal citado.
#
# Si GYM_API_PASSWORD no está definida, gym_api queda SIN contraseña y no puede
# autenticarse por TCP (pg_hba de la imagen oficial exige scram-sha-256):
# cierre por defecto. Se puede fijar después con:
#   ALTER ROLE gym_api PASSWORD '...';   (como superusuario)
#
# Funciona tanto si el entrypoint lo "sourcea" (archivo sin bit de ejecución)
# como si lo ejecuta. No usa "exit" para no terminar el entrypoint al sourcearse.
# =============================================================================
set -e

if [ -n "${GYM_API_PASSWORD:-}" ]; then
    psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet \
         --username "${POSTGRES_USER:-postgres}" \
         --dbname "${POSTGRES_DB:-${POSTGRES_USER:-postgres}}" <<'EOSQL'
\getenv gym_api_password GYM_API_PASSWORD
ALTER ROLE gym_api WITH LOGIN PASSWORD :'gym_api_password';
\unset gym_api_password
EOSQL
    echo "01_gym_api_password.sh: contraseña de gym_api fijada desde GYM_API_PASSWORD."
else
    echo "01_gym_api_password.sh: AVISO: GYM_API_PASSWORD no está definida; gym_api queda sin contraseña y no podrá iniciar sesión por TCP."
fi
