"""
Главный Flask-сервер системы автоматического хранения посылок
"""
from flask import Flask, render_template, request, jsonify
from functools import wraps
from config import Config
from database import Database
from grbl_controller import GRBLController
from gcode_generator import GCodeGenerator

app = Flask(__name__)
app.config['SECRET_KEY'] = Config.SECRET_KEY

db = Database()
grbl = GRBLController()
gcode_gen = GCodeGenerator()

def _validate_config():
    """Санитарные проверки конфига при старте."""
    ok = True
    if Config.DROP_OFF_X >= Config.OFFSET_X:
        print(f"⚠️  DROP_OFF_X={Config.DROP_OFF_X} >= OFFSET_X={Config.OFFSET_X}")
        print("   Зона выдачи должна быть ЛЕВЕЕ первой ячейки. Рекомендуется DROP_OFF_X=0.")
        ok = False
    else:
        print(f"✅ Зона выдачи (X={Config.DROP_OFF_X}) левее первой ячейки (X={Config.OFFSET_X})")

    if Config.DROP_OFF_Z < 0:
        print(f"⚠️  DROP_OFF_Z={Config.DROP_OFF_Z} < 0 — ниже нуля хоминга. Проверьте механику.")
        ok = False

    if Config.LIFT_DISTANCE <= 0:
        print(f"⚠️  LIFT_DISTANCE={Config.LIFT_DISTANCE} — подъём должен быть > 0.")
        ok = False

    return ok


# Простая базовая аутентификация для критических действий
def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or auth.username != Config.ADMIN_USER or auth.password != Config.ADMIN_PASS:
            return jsonify({'error': 'Требуется авторизация'}), 401
        return f(*args, **kwargs)
    return decorated


@app.route('/')
def index():
    cells = db.get_all_cells()
    stats = db.get_system_stats()
    # Динамический расчет размеров сетки
    max_row = max((c['row'] for c in cells), default=0)
    max_col = max((c['col'] for c in cells), default=0)
    return render_template('index.html', cells=cells, stats=stats, 
                          demo_mode=Config.DEMO_MODE, max_row=max_row, max_col=max_col)


@app.route('/register', methods=['POST'])
def register_package():
    try:
        cell_id = int(request.form.get('cell_id'))
        package_id = request.form.get('package_id')
        weight = float(request.form.get('weight', 0))
        dimensions = request.form.get('dimensions', '0x0x0')
        
        success, message = db.register_package(cell_id, package_id, weight, dimensions)
        return jsonify({'success': success, 'message': message})
    except Exception as e:
        return jsonify({'success': False, 'message': f'Ошибка: {str(e)}'}), 400


@app.route('/retrieve/<int:cell_id>', methods=['POST'])
@require_auth  # Защита маршрута выдачи
def retrieve_package(cell_id):
    try:
        cell = db.get_cell_by_id(cell_id)
        if not cell:
            return jsonify({'success': False, 'message': 'Ячейка не найдена'}), 404
        
        # ПРОВЕРКА: Ячейка не должна быть пустой перед запуском механики
        if cell['status'] == 'free':
            return jsonify({'success': False, 'message': 'Ошибка: Ячейка пуста, нечего выдавать'}), 400
        
        gcode_commands = gcode_gen.generate_retrieve_sequence(cell['row'], cell['col'])
        
        # ВЫПОЛНЕНИЕ МЕХАНИКИ
        if not grbl.execute_sequence(gcode_commands):
            return jsonify({'success': False, 'message': 'Ошибка выполнения механики (проверьте Arduino)'}), 500
        
        # ОБНОВЛЕНИЕ БД ТОЛЬКО ПОСЛЕ УСПЕШНОГО ЗАВЕРШЕНИЯ ДВИЖЕНИЯ
        success, message, package_id = db.retrieve_package(cell_id)
        if success:
            return jsonify({'success': True, 'message': message, 'package_id': package_id})
        else:
            return jsonify({'success': False, 'message': f'Механика сработала, но ошибка БД: {message}'}), 500
    except Exception as e:
        return jsonify({'success': False, 'message': f'Критическая ошибка: {str(e)}'}), 500


@app.route('/log')
def log():
    operations = db.get_operations_log(limit=100)
    return render_template('log.html', operations=operations)


@app.route('/monitor')
def monitor():
    stats = db.get_system_stats()
    # Передаем РЕАЛЬНЫЙ статус подключения
    return render_template('monitor.html', stats=stats, demo_mode=Config.DEMO_MODE, 
                          arduino_connected=grbl.connected, grbl_status=grbl.status)


@app.route('/api/status')
def api_status():
    cells = db.get_all_cells()
    stats = db.get_system_stats()
    return jsonify({
        'demo_mode': Config.DEMO_MODE,
        'arduino_connected': grbl.connected,
        'grbl_status': grbl.status,
        'cells': cells,
        'stats': stats
    })

@app.route('/emergency_stop', methods=['POST'])
def emergency_stop():
    success = grbl.emergency_stop()
    if success:
        gcode_gen.reset_position_cache()   # позиция больше не достоверна
        return jsonify({'success': True, 'message': '🚨 АВАРИЙНАЯ ОСТАНОВКА ВЫПОЛНЕНА! Система заблокирована.'})
    return jsonify({'success': False, 'message': 'Не удалось отправить команду остановки'}), 500

@app.route('/reset_alarm', methods=['POST'])
def reset_alarm():
    if Config.DEMO_MODE:
        grbl.status = "Idle"
        return jsonify({'success': True, 'message': 'Демо: Тревога сброшена'})

    grbl._reset_alarm()
    if grbl.enable_homing:
        if grbl.perform_homing():
            gcode_gen.set_known_position(x=0.0, z=0.0)
        else:
            gcode_gen.reset_position_cache()

    if grbl.status == "Idle":
        return jsonify({'success': True, 'message': 'Система сброшена и откалибрована'})
    return jsonify({'success': False, 'message': 'Не удалось сбросить тревогу. Проверьте концевики.'}), 500


if __name__ == '__main__':
    print("="*60)
    print("📦 СИСТЕМА АВТОМАТИЧЕСКОГО ХРАНЕНИЯ ПОСЫЛОК")
    print("="*60)

    _validate_config()

    if Config.DEMO_MODE:
        print("🎭 РЕЖИМ: ДЕМО (без Arduino)")
    else:
        print("🔧 РЕЖИМ: РЕАЛЬНЫЙ (с Arduino)")

    if grbl.connect():
        # После успешного хоминга X=0, Z=0 — зафиксируем в кэше генератора
        if Config.ENABLE_HOMING:
            gcode_gen.set_known_position(x=0.0, z=0.0)

    print("="*60)
    print(f"\n🌐 Веб-интерфейс: http://{Config.HOST}:{Config.PORT}")
    print("📋 Журнал: http://localhost:5000/log")
    print("📊 Мониторинг: http://localhost:5000/monitor")
    print("\nНажмите Ctrl+C для остановки\n")

    app.run(debug=Config.DEBUG, host=Config.HOST, port=Config.PORT, use_reloader=False)