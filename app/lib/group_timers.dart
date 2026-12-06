// Globale Timer: ein Timer für alle Ketten (oder alle einer Gruppe) auf einmal.
//
// Jede Kette speichert ihre Timer selbst (max. 8) und schaltet auch ohne Handy.
// Ein „globaler“ Timer ist ein Timer, der auf allen Ketten der Auswahl gleich eingetragen
// ist. Diese Seite legt ihn überall an und ändert oder löscht ihn überall.
import 'dart:convert';

import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'api.dart';
import 'chain_screen.dart';
import 'devices.dart';
import 'widgets.dart';

class GroupTimersScreen extends StatefulWidget {
  const GroupTimersScreen({super.key, required this.title, required this.group});
  final String title;
  final String? group; // null = alle Ketten

  @override
  State<GroupTimersScreen> createState() => _GroupTimersScreenState();
}

class _GroupTimersScreenState extends State<GroupTimersScreen> {
  static const _max = 8;
  Map<Chain, List<LkTimer>>? _byChain;
  final Map<Chain, Object> _failed = {};
  bool _busy = false;

  List<Chain> get _targets => context
      .read<Devices>()
      .chains
      .values
      .where((c) => widget.group == null || c.group == widget.group)
      .toList()
    ..sort((a, b) => a.name.compareTo(b.name));

  /// Vergleichsschlüssel: gleicher Inhalt = derselbe globale Timer.
  static String _key(LkTimer t) {
    final j = t.toJson();
    j['days'] = (List<int>.from(t.days)..sort());
    return jsonEncode(j);
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final result = <Chain, List<LkTimer>>{};
    _failed.clear();
    await Future.wait(_targets.map((c) async {
      try {
        result[c] = await c.client.timers();
      } catch (e) {
        _failed[c] = e;
      }
    }));
    if (mounted) {
      setState(() => _byChain = result);
    }
  }

  /// Timer, die auf allen erreichbaren Ketten gleich vorhanden sind.
  List<LkTimer> get _common {
    final m = _byChain;
    if (m == null || m.isEmpty) {
      return [];
    }
    final first = m.values.first;
    return first.where((t) => m.values.every((list) => list.any((o) => _key(o) == _key(t)))).toList();
  }

  int get _individual {
    final m = _byChain;
    if (m == null) {
      return 0;
    }
    final common = _common.map(_key).toSet();
    return m.values.fold(0, (n, list) => n + list.where((t) => !common.contains(_key(t))).length);
  }

  bool get _allAntiparallel => _targets.isNotEmpty && _targets.every((c) => c.antiparallel);

  /// Änderung auf allen Ketten ausführen; Fehler je Kette sammeln.
  Future<void> _applyAll(List<LkTimer>? Function(List<LkTimer> current) change, String ok) async {
    final m = _byChain;
    if (m == null) {
      return;
    }
    setState(() => _busy = true);
    final errors = <String>[];
    await Future.wait(m.entries.map((e) async {
      final next = change(e.value.map((t) => LkTimer.fromJson(t.toJson())).toList());
      if (next == null) {
        errors.add('${e.key.name}: schon $_max Timer');
        return;
      }
      try {
        await e.key.client.setTimers(next);
      } catch (err) {
        errors.add('${e.key.name}: ${errorText(err)}');
      }
    }));
    await _load();
    if (!mounted) {
      return;
    }
    setState(() => _busy = false);
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(errors.isEmpty ? ok : 'Nicht überall gespeichert:\n${errors.join('\n')}'),
      duration: Duration(seconds: errors.isEmpty ? 3 : 6),
    ));
  }

  Future<LkTimer?> _dialog(LkTimer t) => showDialog<LkTimer>(
        context: context,
        builder: (_) => TimerDialog(timer: t, antiparallel: _allAntiparallel),
      );

  Future<void> _add() async {
    final t = await _dialog(LkTimer());
    if (t == null) {
      return;
    }
    await _applyAll((list) => list.length >= _max ? null : (list..add(t)), 'Timer auf allen Ketten angelegt');
  }

  Future<void> _edit(LkTimer old) async {
    final t = await _dialog(LkTimer.fromJson(old.toJson()));
    if (t == null) {
      return;
    }
    final k = _key(old);
    await _applyAll((list) => [for (final x in list) _key(x) == k ? t : x], 'Timer überall geändert');
  }

  Future<void> _toggle(LkTimer old, bool enabled) async {
    final k = _key(old);
    await _applyAll(
        (list) => [
              for (final x in list)
                if (_key(x) == k) (LkTimer.fromJson(x.toJson())..enabled = enabled) else x
            ],
        enabled ? 'Timer überall aktiviert' : 'Timer überall pausiert');
  }

  Future<void> _delete(LkTimer old) async {
    final k = _key(old);
    await _applyAll((list) => list.where((x) => _key(x) != k).toList(), 'Timer überall gelöscht');
  }

  Future<void> _deleteAll() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Alle Timer löschen?'),
        content: Text('Löscht alle Timer auf ${_byChain?.length ?? 0} Ketten, auch die einzelnen.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Abbrechen')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Alle löschen')),
        ],
      ),
    );
    if (ok == true) {
      await _applyAll((_) => [], 'Alle Timer gelöscht');
    }
  }

  static const _dayNames = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];

  String _days(List<int> days) {
    if (days.length == 7) {
      return 'täglich';
    }
    final d = List<int>.from(days)..sort();
    if (d.join() == '12345') {
      return 'Mo–Fr';
    }
    if (d.join() == '67') {
      return 'Sa, So';
    }
    return d.map((x) => _dayNames[x - 1]).join(', ');
  }

  @override
  Widget build(BuildContext context) {
    final m = _byChain;
    final common = _common;
    return Scaffold(
      appBar: AppBar(
        title: Text('Timer: ${widget.title}'),
        actions: [
          IconButton(
            tooltip: 'Alle Timer löschen',
            icon: const Icon(Icons.delete_sweep_outlined),
            onPressed: m == null || _busy ? null : _deleteAll,
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: m == null || m.isEmpty || _busy ? null : _add,
        icon: const Icon(Icons.add_alarm),
        label: const Text('Timer für alle'),
      ),
      body: m == null
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(padding: const EdgeInsets.only(bottom: 96), children: [
                if (_busy) const LinearProgressIndicator(),
                ListTile(
                  leading: const Icon(Icons.info_outline),
                  title: Text('Gilt für ${m.length} ${m.length == 1 ? 'Kette' : 'Ketten'}'),
                  subtitle: Text(
                      'Die Timer werden auf jeder Kette gespeichert und laufen auch ohne Handy. '
                      'Höchstens $_max Timer pro Kette.'
                      '${_allAntiparallel ? '' : ' „Wechseln“ geht nur, wenn alle Ketten antiparallel sind.'}'),
                ),
                for (final c in _failed.keys)
                  ListTile(
                    leading: Icon(Icons.wifi_off, color: Theme.of(context).colorScheme.error),
                    title: Text('${c.name}: nicht erreichbar'),
                    subtitle: const Text('Wird bei Änderungen ausgelassen'),
                  ),
                const Divider(),
                if (common.isEmpty)
                  const ListTile(title: Text('Noch keine gemeinsamen Timer'))
                else
                  for (final t in common)
                    ListTile(
                      leading: Switch(value: t.enabled, onChanged: _busy ? null : (v) => _toggle(t, v)),
                      title: Text('${t.on} – ${t.off}'),
                      subtitle: Text('${_days(t.days)} · ${t.brightness} % · '
                          '${Effect.labels[t.effect.type] ?? t.effect.type}'),
                      trailing: IconButton(
                        icon: const Icon(Icons.delete_outline),
                        onPressed: _busy ? null : () => _delete(t),
                      ),
                      onTap: _busy ? null : () => _edit(t),
                    ),
                if (_individual > 0)
                  ListTile(
                    dense: true,
                    title: Text('Dazu $_individual einzelne Timer auf einzelnen Ketten '
                        '(in der Detailansicht der Kette)'),
                  ),
              ]),
            ),
    );
  }
}
