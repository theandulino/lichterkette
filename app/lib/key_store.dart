// Haushaltsschlüssel (32 Byte) für signierte Befehle, sicher im Keystore/Keychain abgelegt.
import 'dart:math';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class KeyStore {
  static const _storage = FlutterSecureStorage();
  static const _name = 'household_key';

  /// Vorhandenen Schlüssel laden oder einen neuen erzeugen.
  static Future<List<int>> loadOrCreate() async {
    final hex = await _storage.read(key: _name);
    if (hex != null && fromHex(hex) != null) {
      return fromHex(hex)!;
    }
    final rnd = Random.secure();
    final key = List<int>.generate(32, (_) => rnd.nextInt(256));
    await _storage.write(key: _name, value: toHex(key));
    return key;
  }

  /// Schlüssel von einem anderen Handy übernehmen (64 Hex-Zeichen).
  static Future<bool> import(String hex) async {
    final key = fromHex(hex.trim());
    if (key == null) {
      return false;
    }
    await _storage.write(key: _name, value: toHex(key));
    return true;
  }

  /// IDs der Ketten, die aus der App entfernt wurden (werden bei der Suche ignoriert).
  static Future<Set<String>> loadHidden() async {
    final v = await _storage.read(key: 'hidden_chains');
    return v == null || v.isEmpty ? <String>{} : v.split(',').toSet();
  }

  static Future<void> saveHidden(Set<String> ids) => _storage.write(key: 'hidden_chains', value: ids.join(','));

  static String toHex(List<int> b) => b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();

  static List<int>? fromHex(String s) {
    if (s.length != 64 || !RegExp(r'^[0-9a-fA-F]+$').hasMatch(s)) {
      return null;
    }
    return List<int>.generate(32, (i) => int.parse(s.substring(2 * i, 2 * i + 2), radix: 16));
  }
}
