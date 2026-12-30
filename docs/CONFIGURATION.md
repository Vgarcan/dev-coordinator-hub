# Instalar y configurar en cualquier sistema

Hay dos piezas. Office es la web privada y se instala una vez. El runner lanza los
agentes y se instala en cada usuario Linux que tenga proyectos. El runner se conecta
a Office por HTTPS. Office nunca se conecta al runner.

| Qué quieres cambiar | Dónde |
| --- | --- |
| Dirección, nombre, claves, zona horaria y datos de la web | `backend/.env` |
| Carpetas, cuentas, límites y jaula de un servidor | `~/.config/dch-runner/config.toml` |
| Runners y sus tokens | Pantalla Proyectos de Office |

Ninguno de esos archivos va a Git. Las carpetas y cuentas se definen solo en el
servidor. Office elige entre ellas y no puede añadir otras.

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

Necesita Linux, Python 3.11 o posterior, git, [bubblewrap](https://github.com/containers/bubblewrap)
y el programa oficial de cada proveedor. Instálalo con el usuario dueño de los proyectos, nunca con root.

```bash
python3 -m venv ~/.local/share/dch-runner
~/.local/share/dch-runner/bin/pip install ./runner
ln -s ~/.local/share/dch-runner/bin/dch-runner ~/.local/bin/dch-runner
```

En Office, abre Proyectos y crea un runner. Después, en el servidor:

```bash
dch-runner init --office https://office.example.com --name casa   # pide el token
dch-runner scan                                  # lista los repositorios
dch-runner allow ~/proyectos/tienda              # autoriza una carpeta
dch-runner login personal                        # inicia sesión en la cuenta
dch-runner doctor                                # comprueba todo
dch-runner run                                   # empieza a trabajar
```

Para dejarlo siempre en marcha, `dch-runner service` muestra una unidad de systemd.
Instalarla requiere permisos de administrador.

### Opciones de config.toml

| Opción | Por defecto | Uso |
| --- | --- | --- |
| `name` | obligatorio | Nombre de este servidor |
| `language` | `"español"` | Idioma de las fichas |
| `state_dir` | `~/.local/state/dch-runner` | Copias temporales y bloqueo |
| `[office] url` | obligatorio | Dirección HTTPS de Office |
| `[office] token_file` | `"token"` | Archivo con el token, permisos 600 |
| `[office] poll_seconds` | `5` | Cada cuánto pregunta si hay trabajo |
| `[limits] timeout_minutes` | `15` | Tiempo máximo de un trabajo |
| `[sandbox] bwrap` | `"bwrap"` | Programa bubblewrap |
| `[sandbox] read_only` | `[]` | Rutas extra que el agente puede leer |
| `[[accounts]] name` | obligatorio | Nombre local de la cuenta |
| `[[accounts]] provider` | obligatorio | `"claude"` por ahora |
| `[[accounts]] home` | `~/.config/claude-profiles/NOMBRE` | Sesión de esa cuenta |
| `[[accounts]] program` | nombre del proveedor | Ruta del programa oficial |
| `[[accounts]] model` | `""` | Vacío usa el de la cuenta |
| `[[folders]] path` | obligatorio | Carpeta autorizada |
| `[[folders]] name` | nombre de la carpeta | Cómo aparece en Office |
| `[[folders]] depth` | `2` | Niveles en los que busca repositorios |

Las rutas admiten `~`, variables de entorno y rutas relativas al archivo. Un nombre mal
escrito produce un error. Los cambios se aplican solos en un minuto. Si el archivo queda
mal, sigue activa la última versión válida. Usa `--config` o `DCH_RUNNER_CONFIG` para
otra ubicación.

### Varias cuentas

Añade un bloque `[[accounts]]` por cuenta y ejecuta `dch-runner login NOMBRE`. Cada
trabajo usa la cuenta elegida. El runner nunca cambia a otra cuando una llega a su
límite. Confirma con tu organización antes de usar una cuenta de trabajo (D-008).

### Qué ve el agente

Trabaja en una jaula con una copia de solo lectura del último commit. Quedan fuera los
archivos ignorados por Git, como `.env`, los cambios sin commit, la carpeta personal,
las claves SSH, los demás proyectos, las otras cuentas y Docker. Sus herramientas solo
leen archivos.

Sí puede leer lo que esté en Git, incluida una clave subida por error, y la sesión de su
propia cuenta. La jaula comparte la red del servidor. Antes de dar al agente herramientas
que ejecuten comandos hay que filtrar esa salida.

### Mover o retirar un runner

Para moverlo, instala el runner en el destino, crea otro token y copia solo la parte de
`config.toml` que siga siendo válida. Inicia sesión de nuevo en cada cuenta. Para
retirarlo, pulsa Revocar en Office y detén el servicio.
