import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import 'devices.dart';
import 'key_store.dart';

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
