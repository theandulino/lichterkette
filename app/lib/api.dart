// Client für die lokale Lichterketten-API v1 (siehe docs/api.md).
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;

class LkApiException implements Exception {
  LkApiException(this.status, this.code, this.message);
  final int status;
  final String code;
  final String message;

  @override
  String toString() => 'HTTP $status $code: $message';
}

class Battery {
  Battery.fromJson(Map<String, dynamic> j)
      : mv = (j['mv'] ?? 0) as int,
        pct = (j['pct'] ?? 0) as int,
        usb = j['usb'] == true,
        charging = j['charging'] == true,
        full = j['full'] == true,
        low = j['low'] == true,
        mah = (j['mah'] as num?)?.toInt(),
        capacityMah = (j['capacity_mah'] as num?)?.toInt(),
        ma = (j['ma'] as num?)?.toInt(),
        runtimeMin = (j['runtime_min'] as num?)?.toInt(),
        runtimeMaxMin = (j['runtime_max_min'] as num?)?.toInt(),
        runtimeOffMin = (j['runtime_off_min'] as num?)?.toInt(),
        chargeMin = (j['charge_min'] as num?)?.toInt();
  final int mv;
  final int pct;
  final bool usb;
  final bool charging;
  final bool full;
  final bool low;

  // Schätzungen der Firmware (ältere Firmware liefert sie nicht: dann null)
  final int? mah;
  final int? capacityMah;
  final int? ma; // + lädt, - entlädt
  final int? runtimeMin; // mit der aktuellen Einstellung
  final int? runtimeMaxMin; // bei 100 % konstant
  final int? runtimeOffMin; // LEDs aus, WLAN an
  final int? chargeMin; // bis voll (nur beim Laden)

  /// Geschätzte Laufzeit bei [brightness] % konstant, interpoliert zwischen „aus“ und „100 %“
  /// (LED-Last ~ Helligkeit^2,2 wie in der Firmware).
  int? runtimeAt(int brightness) {
    final m = mah, off = runtimeOffMin, max = runtimeMaxMin;
    if (m == null || off == null || max == null || off <= 0 || max <= 0) {
      return null;
    }
    final iOff = m / off, iMax = m / max;
    final load = brightness <= 0 ? 0.0 : math.pow(brightness / 100.0, 2.2).toDouble();
    final i = iOff + load * (iMax - iOff);
    return i <= 0 ? null : (m / i).round();
  }
}

/// Dauer in Minuten lesbar: „45 min“, „3 h 20 min“, „2 Tage 5 h“.
String formatDuration(int minutes) {
  if (minutes < 60) {
    return '$minutes min';
  }
  final h = minutes ~/ 60, m = minutes % 60;
  if (h < 10) {
    return m == 0 ? '$h h' : '$h h $m min';
  }
  if (h < 48) {
    return '$h h';
  }
  final d = h ~/ 24, rh = h % 24;
  return rh == 0 ? '$d Tage' : '$d Tage $rh h';
}

class Effect {
  Effect(this.type, {this.periodMs, this.start});
  Effect.fromJson(Map<String, dynamic> j)
      : type = (j['type'] ?? 'static') as String,
        periodMs = j['period_ms'] as int?,
        start = (j['start'] as num?)?.toInt();
  final String type;
  final int? periodMs;
  final int? start;

  Map<String, dynamic> toJson() => {
        'type': type,
        if (periodMs != null) 'period_ms': periodMs,
        if (start != null) 'start': start,
      };

  static const labels = {
    'static': 'Konstant',
    'breathe': 'Atmen',
    'blink': 'Blinken',
    'alternate': 'Wechseln',
  };
}

class LedState {
  LedState.fromJson(Map<String, dynamic> j)
      : on = j['on'] == true,
        brightness = (j['brightness'] ?? 0) as int,
        effect = Effect.fromJson((j['effect'] ?? {}) as Map<String, dynamic>),
        battery = Battery.fromJson((j['battery'] ?? {}) as Map<String, dynamic>);
  bool on;
  int brightness;
  Effect effect;
  Battery battery;
}

class DeviceInfo {
  DeviceInfo.fromJson(Map<String, dynamic> j)
      : id = (j['id'] ?? '') as String,
        name = (j['name'] ?? '') as String,
        group = (j['group'] ?? '') as String,
        fw = (j['fw'] ?? '') as String,
        chain = (j['chain'] ?? 'single') as String,
        paired = j['paired'] == true,
        pairingOpen = j['pairing_open'] == true,
        timeSynced = j['time_synced'] == true,
        rssi = (j['rssi'] ?? 0) as int,
        uptimeS = (j['uptime_s'] as num? ?? 0).toInt();
  final String id;
  final String name;
  final String group;
  final String fw;
  final String chain;
  final bool paired;
  final bool pairingOpen;
  final bool timeSynced;
  final int rssi;
  final int uptimeS;
}

class LkTimer {
  LkTimer({
    this.enabled = true,
    List<int>? days,
    this.on = '17:00',
    this.off = '23:00',
    this.brightness = 60,
    Effect? effect,
  })  : days = days ?? [1, 2, 3, 4, 5, 6, 7],
        effect = effect ?? Effect('static');

  LkTimer.fromJson(Map<String, dynamic> j)
      : enabled = j['enabled'] != false,
        days = ((j['days'] ?? []) as List).cast<int>(),
        on = (j['on'] ?? '17:00') as String,
        off = (j['off'] ?? '23:00') as String,
        brightness = (j['brightness'] ?? 60) as int,
        effect = Effect.fromJson((j['effect'] ?? {}) as Map<String, dynamic>);

  bool enabled;
  List<int> days;
  String on;
  String off;
  int brightness;
  Effect effect;

  Map<String, dynamic> toJson() => {
        'enabled': enabled,
        'days': days,
        'on': on,
        'off': off,
        'brightness': brightness,
        'effect': Effect(effect.type, periodMs: effect.periodMs).toJson(),
      };
}

/// Ein Gerät im WLAN. [key] = Haushaltsschlüssel (32 Byte) für signierte Befehle.
class LkClient {
  LkClient(this.host, this.port, this.key);
  final String host;
  final int port;
  final List<int>? key;

  static const _timeout = Duration(seconds: 5);

  /// HMAC-SHA256 über METHOD \n PATH \n TIME \n BODY (wie lk_auth.c in der Firmware).
  static String signature(List<int> key, String method, String path, String time, List<int> body) =>
      Hmac(sha256, key).convert(<int>[...utf8.encode('$method\n$path\n$time\n'), ...body]).toString();

  /// Ein Versuch. Jede Anfrage wird frisch signiert (Zeitstempel + Replay-Schutz der Firmware).
  Future<Map<String, dynamic>> _send(String method, String path, List<int> bytes, bool sign) async {
    final headers = <String, String>{'Content-Type': 'application/json'};
    if (sign && method != 'GET' && key != null) {
      final t = DateTime.now().millisecondsSinceEpoch.toString();
      headers['X-LK-Time'] = t;
      headers['X-LK-Sig'] = signature(key!, method, path, t, bytes);
    }
    final uri = Uri(scheme: 'http', host: host, port: port, path: path);
    final req = http.Request(method, uri)
      ..headers.addAll(headers)
      ..bodyBytes = bytes;
    final res = await http.Response.fromStream(await req.send().timeout(_timeout));
    final text = utf8.decode(res.bodyBytes);
    final data = text.isEmpty ? <String, dynamic>{} : jsonDecode(text) as Map<String, dynamic>;
    if (res.statusCode >= 400) {
      throw LkApiException(
          res.statusCode, (data['error'] ?? '') as String, (data['message'] ?? '') as String);
    }
    return data;
  }

  /// Die Ketten schlafen zwischen den WLAN-Beacons: bei Netzwerkfehler einmal wiederholen.
  Future<Map<String, dynamic>> _request(String method, String path,
      {Object? body, bool sign = true}) async {
    final bytes = body == null ? <int>[] : utf8.encode(jsonEncode(body));
    Object? lastError;
    for (var attempt = 0; attempt < 2; attempt++) {
      try {
        return await _send(method, path, bytes, sign);
      } on TimeoutException catch (e) {
        lastError = e;
      } on SocketException catch (e) {
        lastError = e;
      } on http.ClientException catch (e) {
        lastError = e;
      }
    }
    throw lastError ?? Exception('nicht erreichbar');
  }

  Future<DeviceInfo> info() async => DeviceInfo.fromJson(await _request('GET', '/api/v1/info'));

  Future<LedState> state() async => LedState.fromJson(await _request('GET', '/api/v1/state'));

  Future<LedState> setState({bool? on, int? brightness, Effect? effect, int? transitionMs}) async {
    final body = <String, dynamic>{
      'on': ?on,
      'brightness': ?brightness,
      'effect': ?effect?.toJson(),
      'transition_ms': ?transitionMs,
    };
    return LedState.fromJson(await _request('POST', '/api/v1/state', body: body));
  }

  Future<Map<String, dynamic>> config() => _request('GET', '/api/v1/config');

  Future<Map<String, dynamic>> setConfig(Map<String, dynamic> changes) =>
      _request('PUT', '/api/v1/config', body: changes);

  Future<List<LkTimer>> timers() async {
    final j = await _request('GET', '/api/v1/timers');
    return ((j['timers'] ?? []) as List)
        .map((e) => LkTimer.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> setTimers(List<LkTimer> timers) =>
      _request('PUT', '/api/v1/timers', body: {'timers': timers.map((t) => t.toJson()).toList()});

  Future<void> identify() => _request('POST', '/api/v1/identify');

  Future<void> reboot() => _request('POST', '/api/v1/reboot');

  /// Werksreset: Kette vergisst WLAN und Schlüssel und startet im Einrichtungsmodus.
  Future<void> factoryReset() => _request('POST', '/api/v1/wifi/reset');

  Future<void> pair(List<int> householdKey) => _request('POST', '/api/v1/pair',
      body: {'key': householdKey.map((b) => b.toRadixString(16).padLeft(2, '0')).join()},
      sign: false);
}
