import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'devices.dart';
import 'home_screen.dart';
import 'key_store.dart';
import 'telemetry.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final key = await KeyStore.loadOrCreate();
  final devices = Devices(key);
  runApp(ChangeNotifierProvider.value(value: devices, child: const LichterketteApp()));
  await devices.start();
  // Statistik (nur opt-in): nach der Suche, damit die Ketten mitgezählt werden; höchstens 1×/Tag
  Timer(const Duration(seconds: 30), () => Telemetry.maybePing(devices));
  Timer.periodic(const Duration(hours: 6), (_) => Telemetry.maybePing(devices));
}

class LichterketteApp extends StatelessWidget {
  const LichterketteApp({super.key});

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFFFFB300); // warmes Lichterketten-Gelb
    return MaterialApp(
      title: 'Lichterketten',
      theme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: seed)),
      darkTheme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: seed, brightness: Brightness.dark)),
      home: const _ConsentGate(child: HomeScreen()),
    );
  }
}

/// Fragt beim ersten Start einmal nach der anonymen Statistik (nur wenn ein Server eingebaut ist).
class _ConsentGate extends StatefulWidget {
  const _ConsentGate({required this.child});
  final Widget child;

  @override
  State<_ConsentGate> createState() => _ConsentGateState();
}

class _ConsentGateState extends State<_ConsentGate> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _ask());
  }

  Future<void> _ask() async {
    if (!Telemetry.available || await Telemetry.consent() != null || !mounted) {
      return;
    }
    final yes = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        title: const Text('Anonyme Statistik senden?'),
        content: const Text(
          'Damit ich sehe, wie viele die App nutzen, kann sie einmal am Tag eine anonyme Meldung '
          'schicken: eine zufällige Installations-ID, App-Version, Android/iOS, Anzahl der Ketten '
          'und deren Firmware-Versionen.\n\n'
          'Keine Namen, keine WLAN-Daten, keine IP-Adressen werden gespeichert. '
          'Jederzeit änderbar unter Einstellungen.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Nein')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Ja, senden')),
        ],
      ),
    );
    await Telemetry.setConsent(yes == true);
    if (yes == true && mounted) {
      unawaited(Telemetry.maybePing(context.read<Devices>()));
    }
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
