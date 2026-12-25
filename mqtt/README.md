# MQTT en local

| Topic | Sens | Message |
|---|---|---|
| `sensors/<carte>/dht11` | carte vers serveur | `{"temperature":5.0,"humidity":60.0}` |
| `devices/<carte>/cmd/led` | serveur vers carte | `ON`, `OFF` ou `AUTO` |
| `devices/<carte>/status` | serveur vers carte | `ALERT` ou `OK` (règle 2 à 8 °C du serveur) |

## Mise en route

1. Installer Mosquitto (droits administrateur) : <https://mosquitto.org/download/>
2. Démarrer le broker dans ce dossier, au choix :
   - `mosquitto -c mosquitto-tp.conf -v` : comme dans le TP, sans mot de passe ;
   - `mosquitto -c mosquitto.conf -v` : avec comptes et droits (recommandé), après création de `passwords.txt`.
3. Dans `server/.env` : `MQTT_HOST=127.0.0.1` et `INGESTION_CHANNEL=mqtt`, plus `MQTT_USERNAME=django` et `MQTT_PASSWORD` si le broker les demande.
4. Lancer Django, puis dans un second terminal : `python manage.py mqtt_subscriber`

Si le service Windows Mosquitto tourne déjà, le port 1883 est occupé : l'arrêter ou modifier sa configuration.

## Tester sans carte

```
mosquitto_pub -h 127.0.0.1 -t sensors/test/dht11 -m "{\"temperature\":25.0,\"humidity\":40}"
mosquitto_sub -h 127.0.0.1 -t devices/esp8266-001/cmd/led -v
```

## Un seul canal enregistre

`INGESTION_CHANNEL` vaut `http` (défaut) ou `mqtt`. L'autre canal n'enregistre rien : `POST /post/` répond 409 en mode MQTT, et le subscriber affiche sans enregistrer en mode HTTP. Comparer les deux ne crée donc jamais de doublon.

## LED

| Mode | LED |
|---|---|
| Automatique | Éteinte : conforme. Clignotement rapide : hors plage. Clignotement lent : pas de Wi-Fi, de broker ou de réponse du serveur |
| Commande `ON` / `OFF` | Allumée ou éteinte pendant 60 secondes avec un bref clignement inverse toutes les 2 secondes, puis retour automatique |

Le clignement évite de confondre « éteinte à distance » et « conforme ». La commande est temporaire pour qu'une LED éteinte à distance ne cache pas durablement une alerte. L'incident et le tableau de bord ne sont jamais modifiés par la LED.

## Changer le programme de la carte

```
.\firmware\flasher.ps1 mqtt -Envoyer    # broker local
.\firmware\flasher.ps1 https -Envoyer   # serveur en ligne
.\firmware\flasher.ps1 http -Envoyer    # serveur local
```

Sans `-Envoyer`, le script compile seulement. Il ne modifie aucun fichier du projet. La version MQTT demande la bibliothèque Arduino `PubSubClient`.
