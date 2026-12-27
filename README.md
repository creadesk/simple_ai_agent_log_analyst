# IT Log Analyst

Modularer, intern betriebener KI-gestützter IT-Analyseagent. Der aktuelle Funktionsumfang umfasst Infrastrukturverwaltung, Dateiannahme und -verarbeitung, Analyse, Retention sowie eine rollenbasierte Web-Oberfläche.

## Inhaltsverzeichnis

- [Voraussetzungen](#voraussetzungen)
- [Lokaler Start](#lokaler-start)
- [Quick Start](#quick-start)
  - [Gemeinsame Datenbank- und Broker-Voraussetzungen](#gemeinsame-datenbank--und-broker-voraussetzungen)
  - [Betriebsart Dienst/systemd](#betriebsart-dienstsystemd)
  - [Betriebsart Docker](#betriebsart-docker)
    - [Voraussetzungen und Konfiguration](#voraussetzungen-und-konfiguration)
    - [Image bauen und starten](#image-bauen-und-starten)
- [SQLite auf PostgreSQL umstellen](#sqlite-auf-postgresql-umstellen)
- [Web-Oberfläche](#web-oberfläche)
- [Rollen und Rechte](#rollen-und-rechte)
- [Private Ollama-Instanz anbinden](#private-ollama-instanz-anbinden)
- [API](#api)
- [Hintergrundverarbeitung und Speicher](#hintergrundverarbeitung-und-speicher)
  - [Prozesslogs](#prozesslogs)
- [Aufbewahrung](#aufbewahrung)
- [Datenschutz-Defaults](#datenschutz-defaults)
- [Umgebungsvariablen](#umgebungsvariablen)
  - [Django und Datenbank](#django-und-datenbank)
  - [Dateien, Speicher und API](#dateien-speicher-und-api)
  - [Hintergrunddienste und Logs](#hintergrunddienste-und-logs)
  - [Aufbewahrung](#aufbewahrung-1)
  - [KI und Maskierung](#ki-und-maskierung)

## Voraussetzungen

- Debian 13 Stable wird für den Direktbetrieb mit systemd empfohlen. Dafür ist Python 3.12 oder neuer erforderlich; Debian 12 benötigt eine separate Python-Installation ab Version 3.12. Docker bringt Python 3.12 im Image mit.
- Redis für Celery und Hintergrundaufgaben, sowohl im systemd- als auch im Docker-Betrieb.
- PostgreSQL 16+ wird für den Betrieb mit mehreren gleichzeitigen Schreibzugriffen empfohlen. SQLite ist ebenfalls möglich, insbesondere für kleinere Installationen und im Docker-Betrieb.
- Docker Engine ist erforderlich, wenn die Betriebsart Docker verwendet wird; für den systemd-Betrieb ist Docker optional.

## Lokaler Start

1. Virtuelle Umgebung erstellen und `pip install -e ".[dev]"` ausführen.
2. `.env.example` nach `.env` kopieren und einen individuellen `DJANGO_SECRET_KEY` eintragen.
3. `python manage.py migrate` und `python manage.py createsuperuser` ausführen.
4. `python manage.py runserver` starten und unter `/health/` prüfen.
5. Organisation und Mitgliedschaften lassen sich zunächst im Django-Admin unter `/admin/` anlegen.

## Quick Start

Die folgenden Schritte sind für Debian 13 Stable mit systemd beschrieben. Debian 13 liefert Python 3.13; das Projekt benötigt Python 3.12 oder neuer ([Debian-Versionen](https://www.debian.org/releases/), [Python-Paket](https://packages.debian.org/stable/python3)). Debian 12 liefert standardmäßig Python 3.11 und benötigt für den systemd-Betrieb eine separate Python-3.12+-Installation; der Docker-Build bringt Python 3.12 mit. Stelle den Projektquellcode vorher bereit. Für die PostgreSQL- und Redis-Beispiele laufen beide Dienste auf demselben Debian-Rechner. Für SQLite kannst du die PostgreSQL-Schritte auslassen.

### Gemeinsame Datenbank- und Broker-Voraussetzungen

```bash
sudo apt update
sudo apt install -y redis-server logrotate openssl curl
sudo systemctl enable --now redis-server
```

Für PostgreSQL (empfohlen, besonders bei parallelen Schreibzugriffen):

```bash
sudo apt install -y postgresql
sudo systemctl enable --now postgresql
sudo -u postgres createuser --pwprompt it_log_analyst
sudo -u postgres createdb --owner=it_log_analyst it_log_analyst
```

`createuser` fragt nach einem Passwort. Verwende es später URL-kodiert in `DATABASE_URL`. Wenn PostgreSQL oder Redis auf einem anderen Rechner läuft, müssen dessen Adresse und Zugangsdaten in der jeweiligen URL stehen und der Dienst muss Verbindungen vom Anwendungsserver annehmen.

### Betriebsart Dienst/systemd

Stelle den Projektquellcode unter `/opt/it-log-analyst` bereit. Hier zum Beispiel Download von Github:
```bash
sudo apt install git
sudo mkdir /opt/it-log-analyst
sudo chown -R <dein_linux_user>:<dein_linux_user> /opt/it-log-analyst
git clone https://github.com/creadesk/simple_ai_agent_log_analyst.git /opt/it-log-analyst --depth 1
```

Dann Python, virtuelle Umgebung und Abhängigkeiten installieren:

```bash
sudo apt install -y python3 python3-venv
sudo useradd --system --user-group --no-create-home \
  --home-dir /opt/it-log-analyst --shell /usr/sbin/nologin itla
sudo chown -R itla:itla /opt/it-log-analyst
sudo -u itla python3 -m venv /opt/it-log-analyst/.venv
sudo -u itla /opt/it-log-analyst/.venv/bin/pip install /opt/it-log-analyst
sudo install -d -o itla -g itla /var/lib/it-log-analyst /var/lib/it-log-analyst/objects /opt/it-log-analyst/logs
```

Lege die Konfiguration an. Erzeuge mit `openssl rand -hex 48` einen geheimen Schlüssel und trage ihn zusammen mit den tatsächlichen Hosts und dem PostgreSQL-Passwort ein:

```bash
sudo -u itla cp /opt/it-log-analyst/.env.example /opt/it-log-analyst/.env
sudo -u itla nano /opt/it-log-analyst/.env
```

Setze dort mindestens:

```env
DJANGO_SECRET_KEY=<mit-openssl-erzeugter-wert>
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,servername-oder-ip
DATABASE_URL=postgresql://it_log_analyst:URL_KODIERTES_PASSWORT@127.0.0.1:5432/it_log_analyst
CELERY_BROKER_URL=redis://127.0.0.1:6379/0
OBJECT_STORAGE_BACKEND=local
OBJECT_STORAGE_LOCAL_ROOT=/var/lib/it-log-analyst/objects
CELERY_WORKER_LOGFILE=/opt/it-log-analyst/logs/celery.log
```

Alternativ für SQLite setze `DATABASE_URL=sqlite:////var/lib/it-log-analyst/db.sqlite3` und lege `/var/lib/it-log-analyst` mit Eigentümer `itla:itla` an. Für die Rechte der geheimen Konfiguration:

```bash
sudo chown root:itla /opt/it-log-analyst/.env
sudo chmod 0640 /opt/it-log-analyst/.env
sudo -u itla /opt/it-log-analyst/.venv/bin/python /opt/it-log-analyst/manage.py migrate
sudo -u itla /opt/it-log-analyst/.venv/bin/python /opt/it-log-analyst/manage.py collectstatic --noinput
sudo -u itla /opt/it-log-analyst/.venv/bin/python /opt/it-log-analyst/manage.py createsuperuser
```

Wenn du SQLite verwendest, entferne in beiden folgenden systemd-Unit-Dateien `postgresql.service` aus den `After=`- und `Requires=`-Zeilen.

Lege den Gunicorn-Dienst an:

```bash
sudo tee /etc/systemd/system/it-log-analyst-web.service >/dev/null <<'EOF'
[Unit]
Description=IT Log Analyst Web (Gunicorn)
After=network-online.target postgresql.service redis-server.service
Wants=network-online.target
Requires=postgresql.service redis-server.service

[Service]
Type=simple
User=itla
Group=itla
WorkingDirectory=/opt/it-log-analyst
EnvironmentFile=/opt/it-log-analyst/.env
ExecStart=/opt/it-log-analyst/.venv/bin/gunicorn --config config/gunicorn.conf.py config.wsgi:application --bind 0.0.0.0:8000 --workers 3
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```

Lege den Celery-Dienst mit Beat an. Beat führt unter anderem die geplante Aufbewahrung aus:

```bash
sudo tee /etc/systemd/system/it-log-analyst-celery.service >/dev/null <<'EOF'
[Unit]
Description=IT Log Analyst Worker (Celery and Beat)
After=network-online.target postgresql.service redis-server.service
Wants=network-online.target
Requires=postgresql.service redis-server.service

[Service]
Type=simple
User=itla
Group=itla
WorkingDirectory=/opt/it-log-analyst
EnvironmentFile=/opt/it-log-analyst/.env
ExecStart=/opt/it-log-analyst/.venv/bin/celery -A config worker --beat --loglevel=INFO --schedule=/opt/it-log-analyst/logs/celerybeat-schedule
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now it-log-analyst-web.service it-log-analyst-celery.service
sudo bash /opt/it-log-analyst/install-logrotate.sh
sudo systemctl status it-log-analyst-web.service it-log-analyst-celery.service --no-pager
curl -f http://127.0.0.1:8000/health/
```

Die Weboberfläche ist unter `http://SERVER:8000/` erreichbar. Erlaube Port 8000 nur in einem vertrauenswürdigen internen Netz. Für Zugriff über unsichere Netze richte davor einen TLS-Reverse-Proxy ein.

### Betriebsart Docker

Das Image startet Gunicorn sowie einen Celery-Worker mit eingebettetem Celery Beat im selben Container. Das Startskript überwacht beide Prozesse, leitet Stoppsignale weiter und beendet den Container, wenn einer der beiden Dienste ausfällt. Docker Compose ist nicht erforderlich. Als Datenbank kann SQLite oder PostgreSQL verwendet werden. Redis muss für Celery in beiden Fällen laufen und vom Container erreichbar sein. PostgreSQL ist bei mehreren gleichzeitigen Schreibzugriffen die robustere Wahl; SQLite eignet sich für kleinere interne Installationen.

#### Voraussetzungen und Konfiguration

- Docker Engine mit `docker build` und `docker run`. Für die aktuelle Installationsanleitung siehe [Docker Engine auf Debian](https://docs.docker.com/engine/install/debian/).
- Einen Redis-Broker sowie entweder SQLite (im persistenten Datenvolume) oder eine PostgreSQL-Datenbank. Redis und PostgreSQL können auf dem Host oder in separat gestarteten Containern laufen.
- Die Projektdatei `.env` mit mindestens diesen Werten (aus `.env.example` kopieren und anpassen):

Docker Engine auf Debian aus dem offiziellen APT-Repository installieren:

```bash
sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg \
  -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin
sudo systemctl enable --now docker
```

Für Docker-Befehle ohne `sudo` kannst du deinen Benutzer der Gruppe `docker` hinzufügen und dich anschließend ab- und wieder anmelden (oder eine neue Sitzung starten):

```bash
sudo usermod -aG docker "$USER"
docker run --rm hello-world
```

Mitgliedschaft in der Gruppe `docker` gewährt weitreichende Rechte, die praktisch Root-Rechten auf dem Rechner entsprechen. Füge deshalb nur vertrauenswürdige Benutzer hinzu. Nach der Neuanmeldung sollten `docker build`, `docker run` und `docker logs` ohne `sudo` funktionieren.

Die folgenden Befehle setzen PostgreSQL und Redis direkt auf dem Debian-Host voraus und verwenden Linux-Hostnetzwerk. Wenn sie in anderen Containern laufen, verbinde alle Container mit einem gemeinsamen Docker-Netzwerk, ersetze `--network host` durch `--network NETZWERKNAME` und ersetze `127.0.0.1` in `.env` durch die jeweiligen Containernamen.

```env
DJANGO_SECRET_KEY=hier-einen-langen-zufaelligen-wert-eintragen
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_SUPERUSER_USERNAME=admin
DJANGO_SUPERUSER_PASSWORD=hier-ein-passwort-eintragen
# PostgreSQL-Variante:
DATABASE_URL=postgresql://it_log_analyst:PASSWORT@127.0.0.1:5432/it_log_analyst
# alternativ SQLite: DATABASE_URL=sqlite:////data/db.sqlite3
CELERY_BROKER_URL=redis://127.0.0.1:6379/0
OBJECT_STORAGE_LOCAL_ROOT=/data/objects
```

Die Beispiel-`.env` verwendet PostgreSQL. Für SQLite ersetze `DATABASE_URL` durch `sqlite:////data/db.sqlite3`; die vier Schrägstriche bezeichnen den absoluten Dateipfad im Container. Setze außerdem für lokale Uploads `OBJECT_STORAGE_LOCAL_ROOT=/data/objects`, damit die Daten im gemounteten Volume liegen. Für `DJANGO_SUPERUSER_PASSWORD` kannst du zum Beispiel mit `openssl rand -hex 32` einen Wert erzeugen. Sonderzeichen in PostgreSQL- oder Redis-Zugangsdaten müssen URL-kodiert werden. Der Debian-Quick-Start nutzt `--network host`, sodass PostgreSQL und Redis auf `127.0.0.1` des Hosts erreichbar bleiben, ohne ihre Bind-Adresse zu öffnen. Ergänze `DJANGO_ALLOWED_HOSTS` um den Hostnamen oder die IP, mit der du die Weboberfläche aufrufst.

`CELERY_WORKER_LOGFILE` darf leer bleiben; dann wird standardmäßig `logs/celery.log` verwendet.

#### Image bauen und starten

Im Projektverzeichnis zuerst lokale, persistente Verzeichnisse anlegen. Das Image läuft als UID `10001`, daher müssen die Verzeichnisse für diese UID beschreibbar sein. `/data` enthält bei SQLite die Datenbankdatei und bei lokaler Speicherung die Uploads unter `/data/objects`:

```bash
mkdir -p logs data/objects
sudo chown -R 10001:10001 logs data
docker build -t it-log-analyst:local .
```

Der Image-Build prüft, ob der Startbefehl `bootstrap_superuser` enthalten ist. Falls ein vorhandener Container dennoch `Unknown command: 'bootstrap_superuser'` meldet, wurde wahrscheinlich ein altes Image oder ein anderer Projektstand gestartet. Entferne den beendeten Container mit `docker rm it-log-analyst`, baue das Image erneut aus dem Projektverzeichnis und starte den Container anschließend wieder. Bei Zweifeln am lokalen Build-Cache kannst du einmalig `docker build --no-cache -t it-log-analyst:local .` verwenden.

Setze in `.env` `DJANGO_SUPERUSER_USERNAME` und `DJANGO_SUPERUSER_PASSWORD`, bevor du eine leere Datenbank zum ersten Mal startest. Bei jedem Containerstart werden zuerst Django-Migrationen ausgeführt. Danach prüft die Anwendung, ob bereits ein Superuser existiert. Falls nicht, wird einer mit den beiden Variablen angelegt; die E-Mail-Adresse bleibt leer. Das Passwort wird nicht gegen Django-Passwortregeln geprüft, daher sind auch einfache Passwörter möglich. Verwende trotzdem ein ausreichend starkes Passwort und schütze die `.env`-Datei. Existiert schon ein Superuser, wird die Erstellung übersprungen und sein Passwort nicht geändert; danach kannst du `DJANGO_SUPERUSER_PASSWORD` aus `.env` entfernen.

Webserver, Worker und Beat gemeinsam starten:

```bash
docker run -d \
  --name it-log-analyst \
  --restart unless-stopped \
  --stop-timeout 1800 \
  --network host \
  --env-file .env \
  -v "$PWD/logs:/app/logs" \
  -v "$PWD/data:/data" \
  it-log-analyst:local
```

Die Oberfläche ist danach unter `http://localhost:8000/` und der Healthcheck unter `http://localhost:8000/health/` erreichbar. Der längere Stop-Timeout gibt Celery Zeit, laufende Analysen sauber abzuschließen. `docker logs it-log-analyst` zeigt Meldungen des Startskripts; Prozesslogs liegen persistent im Hostordner `logs/`. Der Mount für `data/` bewahrt bei SQLite die Datenbank und bei lokalem Dateispeicher die Uploads über Container-Neustarts hinweg. Bei S3/MinIO kann der Mount entfallen, wenn PostgreSQL verwendet wird und die Storage-Variablen gesetzt sind.

Logrotation für die eingebundenen Projektlogs aktivieren:

```bash
sudo bash install-logrotate.sh
```

## SQLite auf PostgreSQL umstellen

Die lokale Standarddatenbank ist `db.sqlite3`. Für PostgreSQL ist der Treiber bereits enthalten. Lege in PostgreSQL eine Datenbank und einen eigenen Benutzer an, zum Beispiel `it_log_analyst`, und erteile diesem Benutzer Zugriff auf die Datenbank. Setze anschließend in `.env`:

```env
DATABASE_URL=postgresql://it_log_analyst:PASSWORT@localhost:5432/it_log_analyst
```

Sonderzeichen im Passwort müssen URL-kodiert werden. Danach im Projektverzeichnis `python manage.py migrate` ausführen. Django legt das Schema in PostgreSQL an. Webprozess und Celery-Worker neu starten; beide verwenden dieselbe `DATABASE_URL`.

Wenn vorhandene SQLite-Daten übernommen werden sollen, Anwendung und Worker zuerst anhalten. Daten aus SQLite exportieren, PostgreSQL konfigurieren und dort migrieren, dann den Export laden:

```bash
python manage.py dumpdata --natural-foreign --natural-primary \
  --exclude contenttypes --exclude auth.permission --exclude admin.logentry \
  --indent 2 > /sicherer/pfad/it-log-analyst.json
# DATABASE_URL in .env auf PostgreSQL setzen
python manage.py migrate
python manage.py loaddata /sicherer/pfad/it-log-analyst.json
```

Bei lokalem Dateispeicher müssen die gespeicherten Dateien zusätzlich aus dem bisherigen `media/`-Verzeichnis an den für PostgreSQL konfigurierten Speicherort kopiert werden. Den Export mit Anwendungsdaten anschließend sicher löschen.

## Web-Oberfläche

Nach `createsuperuser` kannst du im Django-Admin Organisationen und Mitgliedschaften anlegen. Benutzer melden sich anschließend unter `/login/` mit Username und Passwort an; es gibt keine Selbstregistrierung. Die Oberfläche unter `/` bietet Organisationsübersicht, Umgebungs-/Komponenten-/Abhängigkeitsverwaltung, Datei-Upload und Quellenansicht, Analyseläufe sowie Hypothesenpflege. Änderungen sind rollenbasiert und werden bei wichtigen Aktionen auditiert. Das UI nutzt Django-Templates und HTML-Formulare ohne JavaScript.

Für Container-/Produktivbetrieb sammelt der Image-Build `python manage.py collectstatic --noinput` die Stylesheets; WhiteNoise liefert statische Dateien mit Gunicorn aus.

## Rollen und Rechte

Die Rolle wird pro Organisation über `Membership` vergeben. Ein Benutzer kann in verschiedenen Organisationen unterschiedliche Rollen haben. Alle Rechte gelten nur innerhalb der jeweiligen Organisation. Mitgliedschaften werden derzeit im Django-Admin angelegt und verwaltet.

| Rolle | Rechte |
| --- | --- |
| **Owner** | Darf Umgebungen, Komponenten und Abhängigkeiten anlegen, bearbeiten und löschen, Dateien hochladen, Analysen starten und Hypothesen aktualisieren. Zusätzlich kann der Owner Organisationsdaten samt ausgewählter Umgebungen, Komponenten und Abhängigkeiten als JSON exportieren und als neue Organisation importieren. |
| **Administrator** | Darf Infrastruktur verwalten, Dateien hochladen, Analysen starten und Hypothesen aktualisieren. Der Organisations-Import und -Export ist Ownern vorbehalten. |
| **Analyst** | Darf Organisationsdaten, Infrastruktur, Dateien und Analysen ansehen, Analysen starten und Hypothesen aktualisieren. Darf Infrastruktur nicht ändern und keine Dateien hochladen. |
| **Viewer** | Hat Lesezugriff auf Organisationsdaten, Infrastruktur, Dateien und Analyseergebnisse. Darf nichts ändern, keine Dateien hochladen, keine Analysen starten und Hypothesen nicht aktualisieren. |

Die Rollen unterscheiden sich damit vor allem durch Schreibrechte: Owner und Administrator verwalten die Infrastruktur und laden Dateien hoch; Analysten können Analysen und Hypothesen bearbeiten; Viewer lesen ausschließlich. Nur Owner können Organisationen mit ihrer Infrastruktur importieren oder exportieren. Die Django-Admin-Oberfläche ist separat geschützt und dient unter anderem zur Verwaltung von Organisationen und Mitgliedschaften.

## Private Ollama-Instanz anbinden

Die Analyse kann eine private Ollama-Instanz über deren OpenAI-kompatible Chat-Completions-API verwenden. Die Anwendung ruft `{AI_OPENAI_BASE_URL}/chat/completions` auf; deshalb muss `AI_OPENAI_BASE_URL` mit `/v1` enden. Der Ollama-Endpunkt muss vom Webprozess und insbesondere vom Celery-Worker aus erreichbar sein.

Beispiel für `.env` (Modellname an ein in Ollama installiertes Modell anpassen). Ersetze `OLLAMA_HOST` durch den DNS-Namen oder die IP-Adresse deines Ollama-TLS-Proxys:

```env
AI_PROVIDER=openai_compatible
AI_EXTERNAL_ENABLED=true
AI_MASK_SENSITIVE_DATA=true
AI_LOCAL_MODEL_ENABLED=false
AI_OPENAI_BASE_URL=https://OLLAMA_HOST:9000/v1
AI_OPENAI_API_KEY=ollama
AI_MODEL_NAME=gpt-oss:20b
AI_REQUEST_TIMEOUT_SECONDS=45
AI_EMBEDDING_PROVIDER=hashing
```

`AI_EXTERNAL_ENABLED=true` ist auch für eine private Ollama-Instanz erforderlich, weil sie über den kompatiblen Provider angesprochen wird. Die Maskierung muss aktiviert bleiben. `AI_OPENAI_API_KEY` muss einen nichtleeren Wert enthalten; bei Ollama oder dem TLS-Proxy kann dies ein Platzhalter sein, sofern der Proxy keine echte Authentifizierung verlangt. Die Embeddings bleiben mit `AI_EMBEDDING_PROVIDER=hashing` lokal und benötigen keinen Ollama-Embedding-Endpunkt. `AI_LOCAL_MODEL_ENABLED` wählt den Provider derzeit nicht aus.

Für die Diagnose kann `AI_LOG_FULL_EXCHANGES=true` gesetzt werden. Dann protokolliert der Provider den vollständigen Request-Body und Antwort-Body einschließlich HTTP-Fehlerantworten auf INFO-Level. Der API-Key wird nicht protokolliert. Die Anfrage kann analysierte, maskierte Log-/Dokumentinhalte und Antworten mit sensiblen Details enthalten; aktiviere diese Option daher nur gezielt und schalte sie nach der Diagnose wieder aus. Mit dem Standardwert `false` werden diese vollständigen Inhalte nicht protokolliert.

Die Eingabeaufbereitung ist konfigurierbar. `AI_INPUT_MODE=incident_focused` (Standard) priorisiert Fehler- und Warnmeldungen, gruppiert identische Meldungen je Komponente und Schweregrad für die Auswahl repräsentativer Zeilen, ergänzt direkte Nachbarzeilen als Kontext und nimmt bis zu 30 semantische Treffer hinzu. `AI_INPUT_MODE=full` verwendet die breite Quellenauswahl. Die LLM-Eingabe besteht aus Logtexten mit kurzen IDs wie `E1`; Metadaten und die Zuordnung dieser IDs zu echten Quellen bleiben serverseitig. `AI_CONTEXT_MAX_CHARS=16000` begrenzt die Textmenge der Quellen, die an das LLM geht.

Das LLM wird mit JSON-Modus statt einem strikten JSON-Schema angesprochen. Python prüft die Antwortfelder und wandelt die kurzen Beleg-IDs in interne Quellenverweise um. Zeitliche Korrelationen werden unabhängig vom LLM berechnet und in der Anwendung angezeigt; Korrelationsgruppen und deren Ereignislisten gehen nicht in den LLM-Request.

Zeitliche Korrelationen werden unabhängig vom LLM berechnet und in der Anwendung angezeigt. Korrelationsgruppen und deren Ereignislisten werden nicht an das LLM übermittelt.

`AI_REASONING_EFFORT=low` (Standard) fordert bei kompatiblen Modellen eine niedrige Reasoning-Stufe an, um unnötig lange Reasoning-Ausgaben und Laufzeiten zu reduzieren. Der Parameter ist modellabhängig; leere Einstellung lässt ihn im Request weg. Für Ollama kann man die unterstützten Werte mit `/api/show` prüfen. Wird die Antwort trotzdem wegen `finish_reason=length` abgeschnitten, protokolliert die Anwendung nun einen entsprechenden Fehler statt eines irreführenden JSON-Parsefehlers.

Der Provider verlangt HTTPS. Für HTTP-Adressen im privaten Netz ist die bestehende Konfiguration daher nicht ausreichend. Wird Ollama hinter einem TLS-Proxy betrieben, muss dieser HTTPS bis zum API-Pfad `/v1/chat/completions` bereitstellen. Das TLS-Serverzertifikat muss die verwendete IP-Adresse oder den DNS-Namen als Subject Alternative Name enthalten. Der Proxy muss das Serverzertifikat **und alle benötigten Zwischenzertifikate** als vollständige Kette ausliefern. Die ausstellende private Root-CA muss im Trust Store des Systems installiert sein, auf dem Django und Celery laufen. Python prüft die Kette selbst; ein erfolgreicher `curl`-Aufruf mit `-k` beweist keine gültige Zertifikatsprüfung. Zertifikatsprüfungen nicht deaktivieren.

Nach Installation der Root-CA sollte zuerst die Zertifikatsprüfung aus derselben Laufzeitumgebung wie Celery getestet werden. Ein knapper Python-TLS-Test ist:

```bash
python - <<'PY'
import urllib.request
print(urllib.request.urlopen("https://OLLAMA_HOST:9000", timeout=10).read().decode())
PY
```

Er sollte `Ollama is running` ausgeben. Danach lässt sich die OpenAI-kompatible Route samt Modell und JSON-Modus prüfen:

```bash
curl --fail-with-body https://OLLAMA_HOST:9000/v1/chat/completions \
  -H 'Authorization: Bearer ollama' \
  -H 'Content-Type: application/json' \
  -d '{"model":"gpt-oss:20b","temperature":0,"response_format":{"type":"json_object"},"messages":[{"role":"user","content":"Antworte als JSON-Objekt mit dem Feld ok=true."}]}'
```

Falls Python trotz erfolgreichem `curl` mit `CERTIFICATE_VERIFY_FAILED` abbricht, kontrolliere die komplette Kette und den Trust Store. `openssl s_client -connect OLLAMA_HOST:9000 -showcerts -verify_return_error -CAfile /etc/ssl/certs/ca-certificates.crt -CApath /etc/ssl/certs` sollte mit `Verify return code: 0 (ok)` enden. Wenn Python einen abweichenden CA-Pfad benötigt, kann `SSL_CERT_FILE` beziehungsweise `SSL_CERT_DIR` für Django und Celery gesetzt werden; beide Prozesse müssen dieselbe vertrauenswürdige Root-CA nutzen. Nach Änderungen den Webprozess und den Celery-Worker neu starten.

## API

Die authentifizierungspflichtige API liegt unter `/api/v1/`. Sie bietet Listen- und Erstell-Endpunkte für Umgebungen, Komponenten und Beziehungen je Organisation. Mitgliedschaften sind mandantengebunden; Owner und Administratoren dürfen Infrastruktur anlegen, Analysten und Betrachter lesen. Dateien werden per Multipart unter `/api/v1/organizations/{org-id}/files/` mit `file`, `kind` (`log` oder `document`) und `environment` hochgeladen. Die Antwort enthält den persistenten Verarbeitungsstatus.

## Hintergrundverarbeitung und Speicher

Für Worker wird Redis als Celery-Broker erwartet. Lokal können Webprozess und Worker getrennt laufen: `celery -A config worker --loglevel=INFO`. Im Docker-Container startet das Entry-Skript Gunicorn und Celery samt Beat gemeinsam. Persistierte Aufträge, die bei einem nicht verfügbaren Broker noch warten, lassen sich nach Wiederherstellung mit `python manage.py dispatch_pending_ingestion` verteilen.

### Prozesslogs

Die Anwendung legt `logs/` im Projektverzeichnis automatisch an. Gunicorn schreibt Access-Logs nach `logs/gunicorn-access.log` und Fehler- sowie von Django ausgegebene Konsolenmeldungen nach `logs/gunicorn-error.log`. Celery schreibt nach `logs/celery.log`. Die Gunicorn-Konfiguration liegt in `config/gunicorn.conf.py`; der Docker-Start verwendet sie ebenfalls. Celery nutzt standardmäßig denselben Projektpfad; `CELERY_WORKER_LOGFILE` kann ihn überschreiben.

Die Dateien werden nicht von den Prozessen selbst rotiert. Das Projekt stellt dafür eine gemeinsame Logrotate-Regel bereit. Auf einem Linux-System mit installiertem und regelmäßig laufendem `logrotate` installierst du sie einmalig mit `sudo bash install-logrotate.sh`. Die Regel prüft täglich und rotiert beim nächsten Logrotate-Lauf ab 20 MiB; sie behält 14 Archive und komprimiert diese. `copytruncate` ermöglicht die Rotation ohne Prozessneustart. Dabei kann in einem sehr kurzen Zeitfenster während des Kopierens eine Logzeile verloren gehen.

Im Docker-Betrieb liegen die Dateien im Container unter `/app/logs`. Der dokumentierte `docker run`-Befehl bindet dafür den Hostordner `logs/` ein, damit Logs und Celery-Beat-Zustand Container-Neustarts überstehen und Host-Logrotate sie verwalten kann.

`OBJECT_STORAGE_BACKEND=local` nutzt den konfigurierten lokalen Speicherpfad. Für S3/MinIO wird `OBJECT_STORAGE_BACKEND=s3` gesetzt und Bucket, Endpoint sowie Zugangsdaten werden per Umgebung konfiguriert. In dieser Ausbaustufe werden Textlogs zeilenweise als Ereignisse erfasst; Textdokumente und PDFs werden in Textabschnitte zerlegt.

## Aufbewahrung

Die Retention-Werte sind konfigurierbar. Celery Beat führt die Retention täglich um 02:15 UTC aus. Originaldateien werden nach 90 Tagen gelöscht, extrahierte Inhalte nach 30 Tagen ab Verarbeitung, Analyseergebnisse und Audit-Einträge nach 365 Tagen. Dateitombstones erhalten Analyseverweise. `python manage.py report_retention_candidates` zeigt die fälligen Mengen ohne Änderungen an.

## Datenschutz-Defaults

Aufbewahrungswerte sind einstellbar: Originaldateien 90 Tage, extrahierte Inhalte 30 Tage, Analyseergebnisse 365 Tage und Audit-Ereignisse 365 Tage. KI-Aufrufe über kompatible Provider sind standardmäßig deaktiviert und erfordern `AI_EXTERNAL_ENABLED=true` sowie aktive Maskierung. Das gilt auch für eine private Ollama-Instanz.

## Umgebungsvariablen

Die Anwendung liest Werte aus `.env` und aus der Prozessumgebung. Bei systemd ist `.env` zusätzlich als `EnvironmentFile` eingebunden; Docker erhält sie über `--env-file`. Variablen, die hier nicht gesetzt werden, verwenden die genannten Standardwerte.

### Django und Datenbank

| Variable | Beschreibung |
| --- | --- |
| `DJANGO_SECRET_KEY` | Geheimschlüssel für Django-Sitzungen und Signaturen. Muss vor dem Start individuell gesetzt werden. |
| `DJANGO_DEBUG` | Debug-Modus (`true`/`false`); im Betrieb `false` setzen. Standard: `false`. |
| `DJANGO_ALLOWED_HOSTS` | Kommagetrennte Hostnamen/IPs, unter denen die Webanwendung erreichbar ist. Standard: `localhost,127.0.0.1,testserver`. |
| `DATABASE_URL` | Datenbankverbindung, z. B. `postgresql://user:pass@host:5432/db` oder `sqlite:////data/db.sqlite3`. Standard: projektlokales SQLite. |
| `DJANGO_SUPERUSER_USERNAME` | Username für den automatischen Superuser beim Dockerstart, falls die Datenbank noch keinen Superuser enthält. |
| `DJANGO_SUPERUSER_PASSWORD` | Passwort für die einmalige automatische Superuser-Anlage. Wird ignoriert, wenn bereits ein Superuser existiert. Im systemd-Betrieb nicht verwendet. |
| `DJANGO_SETTINGS_MODULE` | Django-Einstellungsmodul; intern standardmäßig `config.settings`. Üblicherweise nicht ändern. |

### Dateien, Speicher und API

| Variable | Beschreibung |
| --- | --- |
| `UPLOAD_MAX_BYTES` | Maximale Größe eines Uploads in Bytes. Standard: `104857600` (100 MiB). |
| `UPLOAD_ALLOWED_EXTENSIONS` | Kommagetrennte erlaubte Dateiendungen. Standard: `.log,.txt,.out,.json,.csv,.md,.pdf`. |
| `OBJECT_STORAGE_BACKEND` | Speicherart: `local` oder `s3`. Standard: `local`. |
| `OBJECT_STORAGE_LOCAL_ROOT` | Lokaler Pfad für Originaldateien. Relative Pfade beziehen sich auf das Projektverzeichnis. Docker-Beispiel: `/data/objects`. |
| `OBJECT_STORAGE_S3_BUCKET` | Bucket für S3/MinIO. Bei Backend `s3` erforderlich. |
| `OBJECT_STORAGE_S3_ENDPOINT_URL` | S3-kompatibler Endpunkt, z. B. MinIO. In `.env.example`: `http://localhost:9000`. |
| `OBJECT_STORAGE_S3_REGION` | S3-Region. Standard: `us-east-1`. |
| `OBJECT_STORAGE_S3_ACCESS_KEY` | S3-Zugangsschlüssel. Leer bedeutet Standard-Credentials der Umgebung verwenden. |
| `OBJECT_STORAGE_S3_SECRET_KEY` | Geheimer S3-Schlüssel. |
| `API_PAGE_SIZE` | Standardseitengröße der REST-API. Standard: `50`. |
| `API_MAX_PAGE_SIZE` | Maximale Seitengröße, die API-Clients anfordern dürfen. Standard: `200`. |

### Hintergrunddienste und Logs

| Variable | Beschreibung |
| --- | --- |
| `CELERY_BROKER_URL` | Redis-Verbindung für Celery, z. B. `redis://127.0.0.1:6379/0`. |
| `CELERY_WORKER_LOGFILE` | Celery-Logdatei. Standard: `logs/celery.log` im Projektverzeichnis. |
| `CELERY_LOG_LEVEL` | Celery-Logstufe im Docker-Startskript. Standard: `INFO`. Im systemd-Beispiel steht die Stufe direkt in der Unit-Datei. |
| `GUNICORN_WORKERS` | Anzahl Gunicorn-Worker im Docker-Startskript. Standard: `3`. Im systemd-Beispiel steht die Anzahl direkt in der Unit-Datei. |
| `GUNICORN_LOG_LEVEL` | Gunicorn-Logstufe. Standard: `info`. |
| `LOG_LEVEL` | Root-Logstufe für Django und Anwendungsmodule. Standard: `INFO`. |
| `INGESTION_STALE_AFTER_MINUTES` | Alter in Minuten, ab dem ein hängender Datei-Verarbeitungsauftrag als veraltet behandelt wird. Standard: `100`. |
| `ANALYSIS_STALE_AFTER_MINUTES` | Alter in Minuten, ab dem ein hängender Analyselauf als veraltet behandelt wird. Standard: `35`. |

### Aufbewahrung

| Variable | Beschreibung |
| --- | --- |
| `RETENTION_RAW_FILES_DAYS` | Aufbewahrung der Originaldateien in Tagen. Standard: `90`. |
| `RETENTION_EXTRACTED_CONTENT_DAYS` | Aufbewahrung extrahierter Inhalte in Tagen. Standard: `30`. |
| `RETENTION_ANALYSIS_RESULTS_DAYS` | Aufbewahrung von Analyseergebnissen in Tagen. Standard: `365`. |
| `RETENTION_AUDIT_EVENTS_DAYS` | Aufbewahrung von Audit-Ereignissen in Tagen. Standard: `365`. |

### KI und Maskierung

| Variable | Beschreibung |
| --- | --- |
| `AI_PROVIDER` | Analyseprovider: `rules` oder `openai_compatible`. Standard: `rules`. |
| `AI_EXTERNAL_ENABLED` | Erlaubt externe KI- und Embedding-Aufrufe. Standard: `false`. |
| `AI_MASK_SENSITIVE_DATA` | Maskiert sensible Inhalte vor externen Aufrufen. Für externe Anbieter muss dies `true` bleiben. Standard: `true`. |
| `AI_LOCAL_MODEL_ENABLED` | Reservierte Kompatibilitätseinstellung; aktiviert derzeit keinen Provider. |
| `AI_LOG_FULL_EXCHANGES` | Protokolliert vollständige LLM-Anfragen und -Antworten. Standard: `false`; kann sensible Protokollinhalte enthalten. |
| `AI_INPUT_MODE` | Eingabeauswahl: `incident_focused` (Standard, priorisiert Auffälligkeiten) oder `full`. |
| `AI_CONTEXT_MAX_CHARS` | Maximale Zeichenmenge für den LLM-Quellenkontext. Standard: `16000`. |
| `AI_REASONING_EFFORT` | Optionale Reasoning-Stufe für kompatible Modelle. Standard: `low`; modellabhängig. |
| `AI_MODEL_NAME` | Modellname für den OpenAI-kompatiblen Analyseprovider. |
| `AI_OPENAI_BASE_URL` | HTTPS-Basis-URL des kompatiblen Providers, üblicherweise mit `/v1`. Standard: `https://api.openai.com/v1`. |
| `AI_OPENAI_API_KEY` | API-Schlüssel für den kompatiblen Provider. |
| `AI_REQUEST_TIMEOUT_SECONDS` | Timeout für externe KI-/Embedding-Aufrufe. Standard: `45`. |
| `AI_MASK_EXTRA_REGEXES` | JSON-Liste zusätzlicher Maskierungsregeln als `[name, regex]`-Paare. Standard: `[]`. |
| `AI_EMBEDDING_PROVIDER` | Embedding-Verfahren: `hashing` (Standard, lokal) oder `openai_compatible`. |
| `AI_EMBEDDING_MODEL` | Modellname, wenn `AI_EMBEDDING_PROVIDER=openai_compatible` gesetzt ist. |

Das Docker-Image setzt zusätzlich `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1` und `OBJECT_STORAGE_LOCAL_ROOT=/data/objects`. Die Werte können beim Containerstart überschrieben werden; bei `.env` muss der gewünschte Storage-Pfad ausdrücklich gesetzt werden.
