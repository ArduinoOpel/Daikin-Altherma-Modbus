# Daikin Altherma 4 Modbus

Onafhankelijke Home Assistant-add-on voor Daikin Altherma 4 R290 All Electric. Gebaseerd op de aangeleverde integratie 2.5.2.

- Modbus TCP-registers uitlezen en optioneel bedienen.
- Automatische HA-entiteiten via MQTT Discovery.
- Elektrisch en thermisch vermogen, COP, dag- en totaalenergie.
- Compressorstarts, draaiuren, ontdooicycli en bevestigde ontdooiduur.
- Persistente dagstanden en diagnostiek; geen losse YAML-pakketten nodig.

## Installatie

Voeg `https://github.com/ArduinoOpel/Daikin-Altherma-Modbus` toe aan de Home Assistant app-store en installeer de add-on. Vul het warmtepomp-IP in onder Configuratie. MQTT wordt automatisch opgehaald uit Supervisor wanneer het MQTT-hostveld leeg is.

Stop/verwijder de oude Daikin-integratie vóór de overstap; laat niet meerdere regelaars dezelfde instellingen tegelijk beschrijven. Maak vooraf een back-up en noteer aangepaste entiteit-ID's. MQTT vraagt de oorspronkelijke standaard-ID's aan, maar HA kan een suffix toevoegen bij naamconflicten. Controleer automations/dashboard vóór het inschakelen van schrijven. Controleer vervolgens de nieuwe meters voordat je `daikin_dagenergie.yaml` en `daikin_dagstatistieken.yaml` verwijdert.

## Bestaande entiteitsnamen herstellen

Versie 1.0.1 kan eenmalig de bestaande MQTT-entiteiten met een numeriek suffix herstellen (bijvoorbeeld `sensor.daikin_altherma_4_3_wegklep_functie_2`). Maak eerst een HA-back-up en schakel de vorige Daikin-integratie uit. Zet in de add-onconfiguratie:

```yaml
herstel_entiteitsnamen: true
oude_daikin_entiteiten_archiveren: true
```

Herstart de add-on en controleer het logboek (ongeveer 1–2 minuten). Alleen eigen MQTT-entiteiten worden hernoemd; inactieve oude Daikin-entiteiten kunnen naar `_oud` worden verplaatst. Actieve of onbekende entiteiten worden niet overschreven. Voor de oude YAML-meters moeten de vervangen helpers eerst uitgeschakeld worden; controleer de meterstanden en geschiedenis vóór de overstap. De lokale hersteladministratie staat in `/data/entiteitsnamen_herstel.jsonl`. Zet beide opties na succesvol herstel weer uit. De add-on gebruikt hiervoor de interne Home Assistant API, die beheerrechten heeft. Controleer automatiseringen, dashboards en historie na het hernoemen; geschiedenis wordt niet gemigreerd.

### Oude YAML-entiteitsnamen met historie vrijmaken (1.0.2)

Maak een volledige HA-back-up inclusief database. Haal de twee vervangen YAML-pakketten uit de configuratie en herstart Home Assistant volledig. Zet vervolgens `herstel_entiteitsnamen: true`, `oude_yaml_registraties_vrijmaken: true` en `oude_daikin_entiteiten_archiveren: false`. Na herstart van de add-on worden alleen de tien bekende oude YAML-entiteitsregistraties vrijgemaakt als de inactiviteit aantoonbaar is. Actieve of onbekende helpers en UI-helpers met een config entry blijven ongemoeid.

De add-on verwijdert geen Recorder-data of statistieken. De oude historie blijft onder de oorspronkelijke ID; eventuele afzonderlijke recente historie onder `_2` of reeds gearchiveerde historie onder `_oud` wordt niet automatisch samengevoegd. Controleer het logboek en zet de opties na herstel uit.

## Configuratie

| Instelling | Betekenis |
|---|---|
| host / port / device_id | Warmtepomp-IP, TCP-poort en Modbus-ID |
| scan_interval / timeout | Meetinterval en time-out in seconden |
| enable_writes | Schrijven toestaan; standaard uit |
| entity_prefix / node_id | HA-naamgeving en stabiele MQTT-identiteit |
| herstel_entiteitsnamen / oude_daikin_entiteiten_archiveren | Optioneel herstel van oorspronkelijke ID's bij overstap; standaard uit |
| oude_yaml_registraties_vrijmaken | Alleen met bevestiging: tien inactieve YAML-registraties vrijmaken, historie niet wissen |
| mqtt | Leeg hostveld = automatisch; anders eigen broker |
| statistieken.tijdzone | Lokale dagwisseling |
| statistieken.max_meetgat_seconden | 0 = 3 × meetinterval; langere meetgaten worden niet geschat |

Tellers beginnen bij de eerste geldige meting; bestaande historische totalen worden niet geïmporteerd. De eerste dag en meetonderbrekingen kunnen onvolledig zijn. De add-on gebruikt de discrete ontdooiingang in plaats van een tekstmatch om ontdooingen te tellen. De live COP blijft de oorspronkelijke berekening. Niet-ondersteunde registers worden niet automatisch aangemaakt totdat ze geldige data leveren.

Onafhankelijk project; niet verbonden aan of goedgekeurd door Daikin.

---

## English

Home Assistant add-on for Daikin Altherma 4 R290 All Electric, based on the supplied 2.5.2 integration. Reads Modbus TCP registers, optionally controls supported settings, and publishes entities via MQTT Discovery. Energy, COP, starts, runtime and defrost statistics persist locally.

Add this repository to the HA app store, configure the heat-pump address and MQTT connection, and start the app. Write access is off by default. Back up and stop the old integration before commissioning; check entity IDs and other dependencies before removing the two legacy YAML packages. Previous meter history is not imported; only measured intervals are counted.

Version 1.0.1 adds optional entity ID recovery. Back up HA and disable the legacy integration, enable `herstel_entiteitsnamen` and `oude_daikin_entiteiten_archiveren`, restart, check the log and disable both options again. Only this add-on's MQTT entities and inactive known legacy entities are renamed; active entities are never overwritten. The HA API is used for this operation. Check automations, history and dashboards afterwards.

Version 1.0.2 can release the ten known inactive YAML entity registrations without purging Recorder data. Back up HA including its database, remove the legacy YAML packages, restart HA, and enable the new option together with entity ID recovery. Existing separate histories under suffixed or archived IDs are not merged.

Independent project, not affiliated with or endorsed by Daikin.
