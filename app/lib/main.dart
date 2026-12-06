import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'devices.dart';
import 'home_screen.dart';
import 'key_store.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final key = await KeyStore.loadOrCreate();
  final devices = Devices(key);
  runApp(ChangeNotifierProvider.value(value: devices, child: const LichterketteApp()));
  await devices.start();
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
      home: const HomeScreen(),
    );
  }
}
