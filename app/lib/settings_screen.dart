import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import 'devices.dart';
import 'key_store.dart';
import 'telemetry.dart';

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key});

  static final _provAndroid =
      Uri.parse('https://play.google.com/store/apps/details?id=com.espressif.provble');
  // Offizielle Projektseite von Espressif, verlinkt die App im App Store
  static final _provIos = Uri.parse('https://github.com/espressif/esp-idf-provisioning-ios');

  @override
  Widget build(BuildContext context) {
    final devices = context.watch<Devices>();
    return Scaffold(
      appBar: AppBar(title: const Text('Einstellungen')),
      body: ListView(children: [
        const ListTile(title: Text('Neue Kette einrichten'), dense: true),
        const ListTile(
          leading: Icon(Icons.bluetooth),
          title: Text('1. WLAN per Bluetooth einrichten'),
          subtitle: Text(
              'Neue Ketten melden sich per Bluetooth als „LK_xxxxxx“. Mit der kostenlosen App '
              '„ESP BLE Provisioning“ von Espressif verbinden, Proof of Possession: lichterkette, '
              'dann WLAN und Passwort eingeben.'),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Wrap(spacing: 8, children: [
            OutlinedButton(
                onPressed: () => launchUrl(_provAndroid, mode: LaunchMode.externalApplication),
                child: const Text('App für Android')),
            OutlinedButton(
                onPressed: () => launchUrl(_provIos, mode: LaunchMode.externalApplication),
                child: const Text('App für iPhone')),
          ]),
        ),
        const ListTile(
          leading: Icon(Icons.key),
          title: Text('2. Koppeln'),
          subtitle: Text('Die Kette erscheint danach hier in der Liste. Antippen → „Mit diesem Handy koppeln“. '
              'Das geht 10 Minuten nach der Einrichtung, sonst vorher den Taster 3× kurz drücken.'),
        ),
        if (devices.hidden.isNotEmpty)
          ListTile(
            leading: const Icon(Icons.visibility),
            title: Text('Entfernte Ketten wieder anzeigen (${devices.hidden.length})'),
            subtitle: const Text('Ketten, die „nur aus der App“ entfernt wurden'),
            onTap: devices.unhideAll,
          ),
        if (Telemetry.available) ...[
          const Divider(),
          const ListTile(title: Text('Statistik'), dense: true),
          const _TelemetryTile(),
        ],
        const Divider(),
        const ListTile(title: Text('Haushaltsschlüssel'), dense: true),
        ListTile(
          leading: const Icon(Icons.copy),
          title: const Text('Schlüssel kopieren'),
          subtitle: const Text('Für ein zweites Handy: dort unter „Schlüssel übernehmen“ einfügen'),
          onTap: () async {
            await Clipboard.setData(ClipboardData(text: KeyStore.toHex(devices.key)));
            if (context.mounted) {
              ScaffoldMessenger.of(context)
                  .showSnackBar(const SnackBar(content: Text('Schlüssel kopiert')));
            }
          },
        ),
        ListTile(
          leading: const Icon(Icons.paste),
          title: const Text('Schlüssel übernehmen'),
          subtitle: const Text('Ersetzt den Schlüssel dieses Handys'),
          onTap: () => _import(context, devices),
        ),
      ]),
    );
  }

  Future<void> _import(BuildContext context, Devices devices) async {
    final ctrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Schlüssel übernehmen'),
        content: TextField(
            controller: ctrl, decoration: const InputDecoration(labelText: '64 Zeichen (0-9, a-f)')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Abbrechen')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Übernehmen')),
        ],
      ),
    );
    if (ok != true) {
      return;
    }
    if (await KeyStore.import(ctrl.text)) {
      devices.updateKey(KeyStore.fromHex(ctrl.text.trim())!);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Schlüssel übernommen')));
      }
    } else if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Ungültiger Schlüssel')));
    }
  }
}

class _TelemetryTile extends StatefulWidget {
  const _TelemetryTile();

  @override
  State<_TelemetryTile> createState() => _TelemetryTileState();
}

class _TelemetryTileState extends State<_TelemetryTile> {
  bool? _on;

  @override
  void initState() {
    super.initState();
    Telemetry.consent().then((v) {
      if (mounted) {
        setState(() => _on = v == true);
      }
    });
  }

  Future<void> _showPayload() async {
    final p = await Telemetry.preview(context.read<Devices>());
    if (!mounted) {
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Das wird gesendet'),
        content: SelectableText(
          '${const JsonEncoder.withIndent('  ').convert(p)}\n\n'
          'Einmal am Tag an ${Telemetry.url}. Die IP-Adresse wird nicht gespeichert.',
          style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
        ),
        actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('OK'))],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(children: [
      SwitchListTile(
        secondary: const Icon(Icons.insights),
        title: const Text('Anonyme Nutzungsstatistik'),
        subtitle: const Text('Einmal am Tag: zufällige ID, App-Version, Anzahl Ketten, Firmware-Versionen'),
        value: _on ?? false,
        onChanged: _on == null
            ? null
            : (v) async {
                await Telemetry.setConsent(v);
                setState(() => _on = v);
                if (v && context.mounted) {
                  await Telemetry.maybePing(context.read<Devices>());
                }
              },
      ),
      ListTile(
        leading: const Icon(Icons.visibility_outlined),
        title: const Text('Was wird gesendet?'),
        onTap: _showPayload,
      ),
    ]);
  }
}
