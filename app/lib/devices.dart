// Gerätesuche (mDNS/Bonjour "_lichter._tcp") und Zustand aller Ketten.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:nsd/nsd.dart' as nsd;

import 'api.dart';
import 'key_store.dart';

/// Eine gefundene Kette mit ihrem letzten bekannten Zustand.
class Chain extends ChangeNotifier {
  Chain(this.id, this.client, {this.name = '', this.group = '', this.chainType = 'single'});

  final String id;
  LkClient client;
  String name;
  String group;
  String chainType;
  DeviceInfo? info;
  LedState? state;
  String? error;
  bool busy = false;

  bool get antiparallel => chainType == 'antiparallel';

  /// Schieberegler bewegt: nur anzeigen, gesendet wird beim Loslassen.
  void previewBrightness(int v) {
    state?.brightness = v;
    notifyListeners();
  }

  Future<void> refresh() async {
    try {
      info = await client.info();
      state = await client.state();
      name = info!.name;
      group = info!.group;
      chainType = info!.chain;
      error = null;
    } catch (e) {
      error = e.toString();
    }
    notifyListeners();
  }

  /// Befehl ausführen und den Zustand aus der Antwort übernehmen.
  Future<void> apply({bool? on, int? brightness, Effect? effect, int? transitionMs}) async {
    busy = true;
    notifyListeners();
    try {
      state = await client.setState(on: on, brightness: brightness, effect: effect, transitionMs: transitionMs);
      error = null;
    } catch (e) {
      error = e.toString();
    } finally {
      busy = false;
      notifyListeners();
    }
  }
}

class Devices extends ChangeNotifier {
  Devices(this.key);

  List<int> key;
  final Map<String, Chain> chains = {};

  /// Aus der App entfernte Ketten: werden bei der Suche nicht mehr angezeigt.
  Set<String> hidden = {};
  nsd.Discovery? _discovery;
  Timer? _poll;
  bool searching = false;

  List<String> get groups {
    final g = chains.values.map((c) => c.group).toSet().toList()..sort();
    return g;
  }

  List<Chain> inGroup(String group) =>
      chains.values.where((c) => c.group == group).toList()..sort((a, b) => a.name.compareTo(b.name));

  Future<void> start() async {
    if (_discovery != null) {
      return;
    }
    searching = true;
    hidden = await KeyStore.loadHidden();
    notifyListeners();
    _discovery = await nsd.startDiscovery('_lichter._tcp', ipLookupType: nsd.IpLookupType.v4);
    _discovery!.addServiceListener(_onService);
    _poll = Timer.periodic(const Duration(seconds: 5), (_) => refreshAll());
  }

  Future<void> stop() async {
    _poll?.cancel();
    _poll = null;
    if (_discovery != null) {
      await nsd.stopDiscovery(_discovery!);
      _discovery = null;
    }
    searching = false;
  }

  static String _txt(Map<String, Uint8List?>? txt, String k) {
    final v = txt?[k];
    return v == null ? '' : utf8.decode(v, allowMalformed: true);
  }

  void _onService(nsd.Service service, nsd.ServiceStatus status) {
    final id = _txt(service.txt, 'id');
    if (id.isEmpty || hidden.contains(id)) {
      return;
    }
    if (status == nsd.ServiceStatus.lost) {
      // nicht sofort entfernen: Ketten im Light-Sleep melden sich manchmal kurz ab
      return;
    }
    final addr = service.addresses?.isNotEmpty == true ? service.addresses!.first.address : service.host;
    if (addr == null || service.port == null) {
      return;
    }
    final client = LkClient(addr, service.port!, key);
    final existing = chains[id];
    if (existing != null) {
      existing.client = client;
    } else {
      final chain = Chain(id, client,
          name: _txt(service.txt, 'name'),
          group: _txt(service.txt, 'group'),
          chainType: _txt(service.txt, 'chain'));
      chain.addListener(notifyListeners);
      chains[id] = chain;
    }
    chains[id]!.refresh();
    notifyListeners();
  }

  Future<void> refreshAll() => Future.wait(chains.values.map((c) => c.refresh()));

  /// Gruppe (oder alle bei group == null) gemeinsam schalten.
  /// Effekte bekommen dieselbe Startzeit, damit die Ketten synchron laufen.
  Future<void> applyGroup(String? group,
      {bool? on, int? brightness, String? effectType, int? periodMs}) async {
    final targets = chains.values.where((c) => group == null || c.group == group);
    Effect? fx;
    if (effectType != null) {
      fx = Effect(effectType,
          periodMs: periodMs, start: DateTime.now().millisecondsSinceEpoch + 1500);
    }
    await Future.wait(targets.map((c) => c.apply(
        on: on,
        brightness: brightness,
        effect: (fx != null && fx.type == 'alternate' && !c.antiparallel) ? Effect('breathe', periodMs: periodMs, start: fx.start) : fx)));
  }

  /// Kette aus der App entfernen. Mit [reset] wird sie vorher auf Werkseinstellungen
  /// zurückgesetzt (WLAN + Schlüssel gelöscht); sonst bleibt sie nur ausgeblendet.
  Future<void> remove(Chain chain, {bool reset = false}) async {
    if (reset) {
      await chain.client.factoryReset();
    } else {
      hidden.add(chain.id);
      await KeyStore.saveHidden(hidden);
    }
    chains.remove(chain.id);
    chain.removeListener(notifyListeners);
    notifyListeners();
  }

  /// Ausgeblendete Ketten wieder anzeigen (die Suche findet sie dann erneut).
  Future<void> unhideAll() async {
    hidden.clear();
    await KeyStore.saveHidden(hidden);
    await stop();
    await start();
    notifyListeners();
  }

  void updateKey(List<int> newKey) {
    key = newKey;
    for (final c in chains.values) {
      c.client = LkClient(c.client.host, c.client.port, key);
    }
    notifyListeners();
  }
}
