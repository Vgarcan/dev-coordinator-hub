# Instalar y configurar en cualquier sistema

Hay dos piezas. Office es la web privada y se instala una vez. El runner lanza los
agentes y se instala en cada usuario Linux que tenga proyectos. El runner se conecta
a Office por HTTPS. Office nunca se conecta al runner.

| Qué quieres cambiar | Dónde |
| --- | --- |
| Dirección, nombre, claves, zona horaria y datos de la web | `backend/.env` |
| Zona permitida, tiempo máximo y jaula de un servidor | `~/.config/dch-runner/config.toml` |
| Servidores, proyectos activos, cuentas, modelos, idioma y pausa | Ajustes, en Office |
| Agentes: cuenta, modelo, esfuerzo e instrucciones | Agentes, en Office |

Ninguno de esos archivos va a Git. La zona permitida se define solo en el servidor.
Office elige dentro de ella y no puede ampliarla. Tampoco envía comandos ni rutas.

## Office

1. Copia `backend/.env.example` a `backend/.env` con permisos 600.
2. Rellena la parte obligatoria. `DCH_PUBLIC_URL` sirve también para los hosts
   permitidos, CSRF y Turnstile. [ACCESS.md](../backend/ACCESS.md) explica cómo generar
   las claves y dar de alta al administrador.
3. Ejecuta `python manage.py migrate` y `python manage.py collectstatic --noinput`.
4. Ejecuta `python manage.py check`. Avisa de lo que falte.
5. Arranca el servidor de aplicaciones. Escucha en `127.0.0.1` si el proxy está en la
   misma máquina.

Las variables anteriores (`DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` y
`TURNSTILE_HOSTNAMES`) siguen funcionando y tienen prioridad.

Los límites de intentos y los códigos TOTP usados se guardan en la base de datos, así
que varios procesos web los comparten. La tabla la crea `migrate`: ejecútalo antes de
reiniciar.

### Base de datos

Con `POSTGRES_DB` en `.env` se usa PostgreSQL, junto con `POSTGRES_USER`,
`POSTGRES_PASSWORD`, `POSTGRES_HOST` y `POSTGRES_PORT`. El usuario necesita permiso para
crear tablas en su esquema y nada más. Haz las copias con `pg_dump`. Sin esa variable se
usa SQLite, suficiente para una persona y un par de runners.

Para pasar de SQLite a PostgreSQL, exporta antes de añadir las variables y carga después:

```bash
umask 077
python manage.py dumpdata --natural-foreign --exclude contenttypes --exclude auth.permission \
  --exclude sessions --output datos.json
# añade POSTGRES_* a backend/.env
python manage.py migrate
python manage.py loaddata datos.json
rm datos.json
```

El archivo contiene hashes de contraseñas y secretos cifrados. Bórralo al terminar. Las
sesiones no se copian: hay que volver a entrar.

En SQLite, para copiar la base de datos usa `sqlite3 db.sqlite3 ".backup copia.sqlite3"`. Copiar solo
el archivo puede dejar fuera los últimos cambios, que están en `db.sqlite3-wal`.

## Runner

Necesita Linux con systemd, Python 3.11 o posterior, git y
[bubblewrap](https://github.com/containers/bubblewrap). Instálalo con el usuario dueño de los
proyectos, nunca con root.

1. En Office, abre **Ajustes**, escribe el código de tu móvil y pulsa **Añadir servidor**.
2. En el servidor, dentro de una copia de este repositorio:

   ```bash
   runner/install.sh --office https://office.example.com --name casa
   ```

3. Escribe en Office el código que aparece en la terminal. El token no se muestra ni se copia.
4. Contesta a las preguntas de la terminal: qué proyectos puede ver Office y si quieres conectar
   una cuenta de Claude.

El instalador deja el runner como servicio del usuario, así que arranca con el servidor. No
necesita administrador. Para actualizar el runner, actualiza la copia del repositorio y repite
`runner/install.sh`: conserva la configuración.

Lo demás se hace en Office. Estos comandos quedan para casos concretos:

| Comando | Cuándo |
| --- | --- |
| `dch-runner allow CARPETA` | Ampliar la zona permitida |
| `dch-runner login CUENTA` | Iniciar sesión en Claude |
| `dch-runner pair` | Volver a conectar un servidor revocado |
| `dch-runner doctor` | Comprobar todo desde la terminal |
| `dch-runner scan` | Listar los repositorios del usuario |
| `dch-runner service` | Volver a crear el servicio |

Sin systemd, usa `dch-runner run` con el gestor de procesos que prefieras.

Fuera de casa, entra por SSH a través de una red privada como Tailscale. No publiques el puerto
de SSH ni añadas una terminal a Office.

### Programas de los proveedores

El runner usa el programa oficial de cada proveedor, instalado en el mismo usuario. Ajustes muestra
cuáles encuentra y su versión.

- **Claude:** sigue la [guía de Claude Code](https://code.claude.com/docs/en/setup).
- **Codex:** usa el programa publicado por OpenAI en un solo archivo. El paquete de npm no sirve,
  porque necesita Node dentro de la jaula. En un equipo x86-64:

  ```bash
  curl -fsSL https://github.com/openai/codex/releases/latest/download/codex-x86_64-unknown-linux-musl.tar.gz \
    | tar -xzO > ~/.local/bin/codex && chmod +x ~/.local/bin/codex
  ```

### Opciones de config.toml

| Opción | Por defecto | Uso |
| --- | --- | --- |
| `name` | obligatorio | Nombre de este servidor |
| `language` | `"español"` | Idioma si no se elige otro en Ajustes |
| `state_dir` | `~/.local/state/dch-runner` | Copias temporales y bloqueo |
| `[office] url` | obligatorio | Dirección HTTPS de Office |
| `[office] token_file` | `"token"` | Archivo con el token, permisos 600 |
| `[office] poll_seconds` | `5` | Cada cuánto pregunta si hay trabajo |
| `[office] web_accounts` | `true` | `false` rechaza las cuentas creadas en Office |
| `[limits] timeout_minutes` | `15` | Tiempo máximo de un trabajo. Ajustes puede bajarlo, no subirlo |
| `[programs] claude`, `[programs] codex` | nombre del proveedor | Ruta del programa oficial |
| `[sandbox] bwrap` | `"bwrap"` | Programa bubblewrap |
| `[sandbox] read_only` | `[]` | Rutas extra que el agente puede leer |
| `[[accounts]] name` | obligatorio | Nombre local de la cuenta |
| `[[accounts]] provider` | obligatorio | `"claude"` o `"codex"` |
| `[[accounts]] home` | `~/.config/PROVEEDOR-profiles/NOMBRE` | Sesión de esa cuenta |
| `[[accounts]] program` | el de `[programs]` | Ruta del programa oficial |
| `[[accounts]] model` | `""` | Vacío usa el de la cuenta |
| `[[folders]] path` | obligatorio | Carpeta de la zona permitida |
| `[[folders]] name` | nombre de la carpeta | Cómo aparece en Office |
| `[[folders]] depth` | `2` | Niveles en los que busca repositorios |

Las rutas admiten `~`, variables de entorno y rutas relativas al archivo. Un nombre mal
escrito produce un error. Los cambios se aplican solos en un minuto. Si el archivo queda
mal, sigue activa la última versión válida. Usa `--config` o `DCH_RUNNER_CONFIG` para
otra ubicación.

### Cuentas y agentes

Añade las cuentas en Ajustes. Puede haber varias del mismo proveedor. También valen las escritas
en `[[accounts]]`, que tienen prioridad.

- **Codex** se conecta desde Ajustes. Office muestra la dirección de OpenAI y un código de un solo
  uso, que caduca a los 15 minutos. Puede que antes tengas que activar el acceso con código de
  dispositivo en los ajustes de seguridad de ChatGPT.
- **Claude** se conecta en la terminal del servidor con `dch-runner login CUENTA`. Anthropic
  [no permite](https://code.claude.com/docs/en/legal-and-compliance) que otras aplicaciones
  intermedien ese inicio de sesión.

Las sesiones las guarda el programa oficial en el servidor. Office nunca las recibe.

Un agente es un nombre, una cuenta, un modelo, un nivel de esfuerzo y unas instrucciones. Por ahora
solo puede leer: responde encargos y propone fichas. Cada trabajo guarda los valores con los que se
pidió. El runner nunca cambia a otra cuenta cuando una llega a su límite. Confirma con tu
organización antes de usar una cuenta de trabajo (D-008).

### Cambios delicados

Añadir servidores o cuentas, iniciar sesión y activar proyectos piden otra vez el código del móvil,
que vale 10 minutos. Quitar acceso no lo pide. Los cambios quedan en Ajustes, en Últimos cambios.

### Qué ve el agente

Trabaja en una jaula con una copia de solo lectura del último commit. Quedan fuera los
archivos ignorados por Git, como `.env`, los cambios sin commit, la carpeta personal,
las claves SSH, los demás proyectos, las otras cuentas y Docker. Con Claude, sus herramientas solo
leen archivos. Codex lee mediante comandos, que se ejecutan sin red, sin poder escribir y sin ver la
sesión de la cuenta.

Sí puede leer lo que esté en Git, incluida una clave subida por error. Con Claude, también la
sesión de su propia cuenta. La jaula comparte la red del servidor. Antes de dar al agente herramientas
que ejecuten comandos hay que filtrar esa salida.

### Mover o retirar un runner

Para moverlo, instala el runner en el destino con otro nombre e inicia sesión de nuevo en cada
cuenta. Para retirarlo, pulsa **Revocar acceso** en Ajustes y ejecuta
`systemctl --user disable --now dch-runner` en el servidor.
