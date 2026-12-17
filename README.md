# Daikin Altherma 4 Modbus

![Daikin-logo](daikin_altherma_modbus/logo.png)

Onafhankelijke Home Assistant-add-on voor Daikin Altherma 4 R290 All Electric. Gebaseerd op de aangeleverde integratie 2.5.2.

- Modbus TCP-registers uitlezen en optioneel bedienen.
- Automatische HA-entiteiten via MQTT Discovery.
- Elektrisch en thermisch vermogen, COP, dag- en totaalenergie.
- Compressorstarts, draaiuren, ontdooicycli en bevestigde ontdooiduur.
- Persistente dagstanden en diagnostiek; geen losse YAML-pakketten nodig.

## Installatie

Voeg `https://github.com/ArduinoOpel/Daikin-Altherma-Modbus` toe aan de Home Assistant app-store en installeer de add-on. Vul het warmtepomp-IP in onder Configuratie. MQTT wordt automatisch opgehaald uit Supervisor wanneer het MQTT-hostveld leeg is.

Stop/verwijder de oude Daikin-integratie vóór de overstap; laat niet meerdere regelaars dezelfde instellingen tegelijk beschrijven. Maak vooraf een back-up en noteer aangepaste entiteit-ID's. MQTT vraagt de oorspronkelijke standaard-ID's aan, maar HA kan een suffix toevoegen bij naamconflicten. Controleer automations/dashboard vóór het inschakelen van schrijven. Controleer vervolgens de nieuwe meters voordat je `daikin_dagenergie.yaml` en `daikin_dagstatistieken.yaml` verwijdert.

## Update naar 2.0

De tijdelijke migratieopties uit 1.0.2 zijn verwijderd, inclusief de bijbehorende Home Assistant-beheerrechten. De MQTT-identiteit, entiteitsnamen en lokaal opgeslagen dag- en totaalstanden blijven ongewijzigd. Wie nog een bestaande installatie moet migreren kan eerst de [documentatie van 1.0.2](https://github.com/ArduinoOpel/Daikin-Altherma-Modbus/blob/c5c801fd1b40d582c8f4a755be34633ea709e758/README.md) raadplegen. Bestaande Recorder-historie wordt in 2.0 niet gewijzigd of samengevoegd.

## Configuratie

| Instelling | Betekenis |
|---|---|
| host / port / device_id | Warmtepomp-IP, TCP-poort en Modbus-ID |
| scan_interval / timeout | Meetinterval en time-out in seconden |
| enable_writes | Schrijven toestaan; standaard uit |
| entity_prefix / node_id | HA-naamgeving en stabiele MQTT-identiteit |
| mqtt | Leeg hostveld = automatisch; anders eigen broker |
| statistieken.tijdzone | Lokale dagwisseling |
| statistieken.max_meetgat_seconden | 0 = 3 × meetinterval; langere meetgaten worden niet geschat |

Tellers beginnen bij de eerste geldige meting; bestaande historische totalen worden niet geïmporteerd. De eerste dag en meetonderbrekingen kunnen onvolledig zijn. De add-on gebruikt de discrete ontdooiingang in plaats van een tekstmatch om ontdooingen te tellen. De live COP blijft de oorspronkelijke berekening. Niet-ondersteunde registers worden niet automatisch aangemaakt totdat ze geldige data leveren.

Onafhankelijk project; niet verbonden aan of goedgekeurd door Daikin. Daikin-beeldmerk afkomstig uit [Home Assistant Brands](https://github.com/home-assistant/brands/tree/master/custom_integrations/daikin_onecta) en aangepast aan app-storeformaten. Het merk blijft eigendom van de rechthebbende.

---

## English

Home Assistant add-on for Daikin Altherma 4 R290 All Electric, based on the supplied 2.5.2 integration. Reads Modbus TCP registers, optionally controls supported settings, and publishes entities via MQTT Discovery. Energy, COP, starts, runtime and defrost statistics persist locally.

Add this repository to the HA app store, configure the heat-pump address and MQTT connection, and start the app. Write access is off by default. Back up and stop the old integration before commissioning; check entity IDs and other dependencies before removing the two legacy YAML packages. Previous meter history is not imported; only measured intervals are counted.

Version 2.0 removes the temporary migration options and their Home Assistant administrator permissions. MQTT entity identities and locally stored statistics are unchanged.

Independent project, not affiliated with or endorsed by Daikin.
