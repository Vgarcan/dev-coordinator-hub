# Acceso privado a Django

Ejecuta los comandos desde la raíz del repositorio con el usuario del servicio.
Mantén el código, SQLite, Git y el entorno virtual fuera de las rutas que sirve
el servidor de archivos. La demo se conserva en `docs/demo.html`.

## Configuración

En una instalación nueva crea `backend/.env` con permisos 600 a partir de
`.env.example`. Conserva el archivo existente al actualizar. Genera
`DJANGO_SECRET_KEY` con `secrets.token_urlsafe(64)` y `MFA_ENCRYPTION_KEY`
con `cryptography.fernet.Fernet.generate_key().decode()`. Guarda una copia
cifrada de la clave MFA aparte de SQLite. Cambiarla invalida los secretos TOTP.

En Cloudflare Turnstile crea un widget para el dominio exacto de la oficina.
Introduce la clave pública en `TURNSTILE_SITE_KEY` y la privada en
`TURNSTILE_SECRET_KEY`. Configura `TURNSTILE_HOSTNAMES` con los dominios
autorizados. Reinicia Django después de editar el archivo. Si faltan claves,
el acceso queda cerrado. El widget requiere un dominio válido. Usa el nombre
DNS también en la LAN, con HTTPS y un certificado válido.

## Alta y recuperación

En una terminal privada, sin grabación, ejecuta lo siguiente. Sustituye
`miusuario` por el nombre elegido durante el alta.

```bash
source .venv/bin/activate
python backend/manage.py migrate
python backend/manage.py createsuperuser
python backend/manage.py enroll_totp miusuario
```

Introduce la contraseña y copia la clave de configuración en el autenticador
como TOTP de seis dígitos y 30 segundos. Confirma el código actual en la
terminal. Para entrar en `/accounts/login/`, completa Turnstile, introduce
usuario y contraseña y confirma el siguiente código en `/accounts/code/`.
Cada administrador necesita su propio dispositivo registrado. Para sustituirlo
usa `python backend/manage.py enroll_totp miusuario --replace` desde la
terminal privada. Al confirmar el nuevo código se cierran todas las sesiones.

## Publicación

Envía todas las rutas al servicio Django por HTTPS. Si terminas TLS en un
proxy, configura el esquema seguro en el servidor de aplicaciones y elimina
las cabeceras de proxy aportadas por clientes. Evita la caché de páginas y
API en el proxy y en Cloudflare. Sirve únicamente los recursos de collectstatic
desde una carpeta pública independiente. Conserva los directorios privados
en 700 y los secretos y SQLite en 600. Los límites de intentos y el control de
reutilización de códigos se guardan en la base de datos y los comparten todos los
procesos. Ejecuta `migrate` antes de reiniciar.

El acceso exige un superusuario activo con permisos de personal, contraseña
y TOTP. Esta política también bloquea los clientes de API que solo presentan
un token. La única excepción son las rutas `/runner/v1/`, que exigen el token de un runner. Entre ellas, `/runner/v1/pair/` recibe a los servidores nuevos,
que aún no tienen token, y solo responde durante los 15 minutos siguientes a pulsar **Añadir servidor**. Las pruebas de vistas aisladas comprueban los permisos internos
de cada vista. Las pruebas de acceso comprueban el conjunto con el filtro activo.
