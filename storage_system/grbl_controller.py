"""
Контроллер для связи с Arduino через GRBL
Включает программный хоминг по осям X и Z с двумя концевиками на каждой оси.
"""
import serial
import time
from typing import List, Optional
from config import Config


class GRBLController:
    def __init__(self):
        self.port = Config.SERIAL_PORT
        self.baud = Config.BAUD_RATE
        self.demo_mode = Config.DEMO_MODE
        self.enable_homing = Config.ENABLE_HOMING
        self.serial_conn: Optional[serial.Serial] = None
        self.connected = False
        self.status = "Disconnected"  # Idle, Run, Alarm, Disconnected
        
        # Параметры хоминга из конфига
        self.home_distance = Config.HOME_DISTANCE
        self.pull_off_distance_x = Config.PULL_OFF_DISTANCE_X
        self.pull_off_distance_z = Config.PULL_OFF_DISTANCE_Z
        self.pull_off_speed_x = Config.PULL_OFF_SPEED_X
        self.pull_off_speed_z = Config.PULL_OFF_SPEED_Z
        self.max_pull_attempts = Config.MAX_PULL_ATTEMPTS
        
        # Скорости хоминга (движение к концевику)
        self.speed_x = Config.TRAVEL_SPEED_X
        self.speed_z = Config.TRAVEL_SPEED_Z
        
        # Таймауты
        self.timeout_command = 10.0
        self.timeout_homing = 120.0
        self.timeout_unlock = 5.0
        self.timeout_status_poll = 0.00005
    
    def log(self, message: str):
        """Вывод в консоль"""
        print(message)
    
    def connect(self) -> bool:
        if self.demo_mode:
            self.log("🎭 [ДЕМО] Подключение к GRBL пропущено")
            self.connected = True
            self.status = "Idle"
            return True
        
        try:
            self.log(f"🔌 Подключение к {self.port} на скорости {self.baud}...")
            self.serial_conn = serial.Serial(self.port, self.baud, timeout=2)
            time.sleep(2)
            
            # Сброс буфера
            self.serial_conn.write(b'\r\n\r\n')
            time.sleep(1)
            while self.serial_conn.in_waiting:
                line = self.serial_conn.readline().decode('utf-8').strip()
                if line:
                    self.log(f"  📥 Начальный ответ: {line}")
            
            # Разблокировка
            self._send_raw('$X', timeout=self.timeout_unlock)
            time.sleep(0.5)
            
            # Хоминг
            if self.enable_homing:
                if not self.perform_homing():
                    self.log("⚠️ Ошибка хоминга! Проверьте концевые выключатели.")
                    self.status = "Alarm"
                    return False
            else:
                self.log("⚠️ Калибровка пропущена (ENABLE_HOMING=False).")
            
            self.connected = True
            self.status = "Idle"
            self.log("✅ GRBL подключен и готов к работе")
            return True
        except Exception as e:
            self.log(f"❌ Ошибка подключения: {e}")
            self.connected = False
            self.status = "Disconnected"
            return False
    
    def disconnect(self):
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
        self.connected = False
        self.status = "Disconnected"
        self.log("🔌 Отключено от GRBL")
    
    def _clear_buffer(self):
        """Очистка входного буфера"""
        if self.demo_mode or not self.serial_conn:
            return
        time.sleep(0.05)
        while self.serial_conn.in_waiting:
            self.serial_conn.readline()
    
    def _send_raw(self, command: str, timeout: float = 5.0) -> bool:
        """Отправка команды с ПОДРОБНЫМ логированием. Ждёт 'ok'."""
        if self.demo_mode:
            self.log(f"  📤 [ДЕМО] {command}")
            time.sleep(0.3)
            return True
        
        try:
            self._clear_buffer()
            self.log(f"  📤 Отправка: {command}")
            self.serial_conn.write((command + '\n').encode())
            start_time = time.time()
            
            while time.time() - start_time < timeout:
                response = self.serial_conn.readline().decode('utf-8').strip()
                
                if not response:
                    continue
                
                self.log(f"  📥 Ответ GRBL: {response}")
                
                if response == 'ok':
                    return True
                elif response.startswith('error'):
                    self.log(f"  ⚠️ Ошибка GRBL: {response} (Команда: {command})")
                    return False
                elif response.startswith('ALARM'):
                    self.log(f"  🚨 ALARM: {response}")
                    return False
                elif response.startswith('<') or response.startswith('[MSG'):
                    continue
            
            self.log(f"  ❌ Тайм-аут на команду: {command}")
            return False
        except Exception as e:
            self.log(f"  ❌ Ошибка связи: {e}")
            self.connected = False
            return False
    
    def _send_raw_bytes(self, data: bytes):
        """Отправка сырых байт (для Ctrl+X)"""
        if self.demo_mode:
            self.log(f"  📤 [ДЕМО] RAW: {data}")
            return
        try:
            self.log(f"  📤 Отправка RAW: {data}")
            self.serial_conn.write(data)
        except Exception as e:
            self.log(f"  ❌ Ошибка отправки raw: {e}")
    
    def _get_status(self) -> str:
        """Запрос текущего статуса GRBL через '?' с логированием"""
        if self.demo_mode:
            return 'Idle'
        
        try:
            self.serial_conn.write(b'?')
            time.sleep(0.2)
            
            while self.serial_conn.in_waiting:
                line = self.serial_conn.readline().decode('utf-8').strip()
                if line.startswith('<'):
                    self.log(f"  📊 Статус: {line}")
                    if '<Idle' in line:
                        return 'Idle'
                    elif '<Run' in line:
                        return 'Run'
                    elif '<Alarm' in line:
                        return 'Alarm'
                    elif '<Hold' in line:
                        return 'Hold'
            
            return 'Unknown'
        except Exception as e:
            self.log(f"  ⚠️ Ошибка получения статуса: {e}")
            return 'Unknown'
    
    def _get_status_raw(self) -> str:
        """Получить сырую строку статуса GRBL"""
        if self.demo_mode:
            return ''
        
        try:
            self.serial_conn.write(b'?')
            time.sleep(0.3)
            
            while self.serial_conn.in_waiting:
                line = self.serial_conn.readline().decode('utf-8').strip()
                if line.startswith('<'):
                    return line
            
            return ''
        except Exception as e:
            self.log(f"  ⚠️ Ошибка получения статуса: {e}")
            return ''
    
    def _wait_for_motion_complete(self, timeout: float = None) -> str:
        """
        Ждёт завершения движения с ПОДРОБНЫМ логированием.
        Читает как ответы на '?', так и спонтанные сообщения GRBL (ALARM).
        """
        if timeout is None:
            timeout = self.timeout_homing
        
        if self.demo_mode:
            self.log("  🎭 [ДЕМО] Ожидание завершения движения (симуляция)...")
            return 'Idle'
        
        self.log(f"  ⏳ Ожидание завершения движения (таймаут: {timeout:.0f} сек)...")
        start_time = time.time()
        last_status = 'Unknown'
        
        while time.time() - start_time < timeout:
            # Читаем ВСЕ доступные данные из Serial
            while self.serial_conn.in_waiting:
                try:
                    line = self.serial_conn.readline().decode('utf-8').strip()
                    if not line:
                        continue
                    
                    self.log(f"  📥 Serial: {line}")
                    
                    # GRBL сам отправляет ALARM при срабатывании концевика
                    if line.startswith('ALARM'):
                        self.log("     🚨 Получен ALARM от GRBL!")
                        return 'Alarm'
                    
                    # Парсим статус-отчёты
                    if line.startswith('<'):
                        if '<Idle' in line:
                            return 'Idle'
                        elif '<Alarm' in line:
                            return 'Alarm'
                except Exception as e:
                    self.log(f"  ⚠️ Ошибка чтения Serial: {e}")
            
            # Дополнительно опрашиваем статус через '?'
            status = self._get_status()
            
            if status != last_status:
                if status == 'Run':
                    self.log("     🔄 Движение...")
                elif status == 'Idle':
                    self.log("     ✅ Движение завершено (Idle)")
                elif status == 'Alarm':
                    self.log("     🚨 Сработал концевик (Alarm)")
                last_status = status
            
            if status in ('Idle', 'Alarm'):
                return status
            
            time.sleep(self.timeout_status_poll)
        
        self.log(f"  ❌ Тайм-аут ожидания завершения движения ({timeout:.0f} сек)")
        return 'Timeout'
    
    def _reset_alarm(self) -> bool:
        """Сброс ALARM с двойной попыткой"""
        self.log("   Пробуем разблокировку ($X)...")
        
        if self._send_raw('$X', timeout=self.timeout_unlock):
            self.log("   ✅ Система разблокирована")
            return True
        
        self.log("   ⚠️ Первый $X не сработал, пробуем Ctrl+X...")
        self._send_raw_bytes(b'\x18')
        time.sleep(1.5)
        self._clear_buffer()
        
        self.log("   Повторная попытка $X...")
        if self._send_raw('$X', timeout=self.timeout_unlock):
            self.log("   ✅ Система разблокирована после Ctrl+X")
            return True
        
        self.log("   ❌ Не удалось разблокировать систему")
        return False
    
    def _get_pull_off_speed(self, axis: str) -> int:
        """Возвращает скорость отъезда для указанной оси"""
        if axis == 'X':
            return self.pull_off_speed_x
        elif axis == 'Z':
            return self.pull_off_speed_z
        return 500  # По умолчанию
    
    def _get_pull_off_distance(self, axis: str) -> float:
        """Возвращает расстояние отъезда от концевика для указанной оси."""
        if axis == 'X':
            return self.pull_off_distance_x
        elif axis == 'Z':
            return self.pull_off_distance_z
        return 5.0  # По умолчанию
    
    def _move_to_endstop_and_pull_off(self, axis: str, direction: str, speed: int) -> bool:
        """
        Движение к концевику + отъезд с отключением Hard Limits.
        """
        reverse_dir = '-' if direction == '+' else '+'
        pull_off_speed = self._get_pull_off_speed(axis)
        
        self.log(f"   Движение к концевику {axis}{direction} на {self.home_distance} мм (скорость: {speed} мм/мин)...")
        
        if not self._send_raw('G91'):
            return False
        
        cmd = f"G1 {axis}{direction}{self.home_distance} F{speed}"
        if not self._send_raw(cmd, timeout=self.timeout_command):
            self.log("   ❌ Команда не принята GRBL")
            return False
        
        final_status = self._wait_for_motion_complete(timeout=self.timeout_homing)
        
        if final_status != 'Alarm':
            if final_status == 'Idle':
                self.log(f"   ⚠️ Концевик {axis}{direction} НЕ сработал!")
                self.log(f"   Платформа проехала {self.home_distance} мм без остановки.")
            else:
                self.log(f"   ❌ Неожиданный статус: {final_status}")
            self.log("   ПРОВЕРЬТЕ: $21=1 (Hard Limits включены)?")
            return False
        
        self.log(f"   ✅ Концевик {axis}{direction} сработал (ALARM)")
        
        if not self._reset_alarm():
            return False
        
        self.log("   ⚠️ Отключение Hard Limits ($21=0) для отъезда...")
        if not self._send_raw('$21=0', timeout=self.timeout_unlock):
            self.log("   ❌ Не удалось отключить Hard Limits")
            return False
        
        pull_distance = self._get_pull_off_distance(axis)
        
        for attempt in range(1, self.max_pull_attempts + 1):
            self.log(f"   Попытка {attempt}/{self.max_pull_attempts}: отъезд на {pull_distance} мм в сторону {axis}{reverse_dir} (скорость: {pull_off_speed} мм/мин)...")
            
            if not self._send_raw('G91'):
                return False
            
            if not self._send_raw(
                f"G1 {axis}{reverse_dir}{pull_distance} F{pull_off_speed}",
                timeout=self.timeout_command
            ):
                self.log("   ❌ Не удалось отъехать от концевика")
                return False
            
            pull_status = self._wait_for_motion_complete(timeout=10.0)
            if pull_status != 'Idle':
                self.log(f"   ⚠️ Неожиданный статус после отъезда: {pull_status}")
                return False
            
            self.log("   Проверка состояния концевиков...")
            status_line = self._get_status_raw()
            
            if status_line and f'Pn:{axis}' in status_line:
                self.log(f"   ⚠️ Концевик {axis} всё ещё нажат! Отъезжаем ещё...")
                pull_distance += 10
                continue
            else:
                self.log(f"   ✅ Концевик {axis} отпущен")
                break
        else:
            self.log(f"   ❌ Не удалось отъехать от концевика после {self.max_pull_attempts} попыток")
            return False
        
        self.log("   ✅ Включение Hard Limits обратно ($21=1)...")
        if not self._send_raw('$21=1', timeout=self.timeout_unlock):
            self.log("   ⚠️ Не удалось включить Hard Limits (продолжаем)")
        
        self.log(f"   ✅ Отъезд завершён")
        return True
    
    def _set_axis_zero(self, axis: str, coord_system: int = 1):
        """
        Установить {axis}=0 в указанной системе координат GRBL.
        coord_system: 1..6 = G54..G59. По умолчанию P1 (G54 — активная в GRBL).
        """
        self.log(f"   Установка {axis}=0 в P{coord_system} (G{53 + coord_system})...")

        if not self._send_raw('G90'):
            return False

        if not self._send_raw(f"G10 L20 P{coord_system} {axis}0"):
            return False

        self.log(f"   ✅ {axis}=0 установлен")
        return True
    
    def perform_homing(self) -> bool:
        """
        Упрощённый цикл хоминга по осям X и Z.
        
        Порядок движения:
        Ось X: -X до левого концевика → отъезд → X=0
        Ось Z: -Z до нижнего концевика → отъезд → Z=0
        """
        self.log("\n" + "="*60)
        self.log("🚀 ЗАПУСК ХОМИНГА ПО ОСЯМ X и Z")
        self.log("="*60)
        
        self.log("\n🔍 Проверка настроек GRBL...")
        self.log("⚠️  КРИТИЧЕСКИ ВАЖНО: убедитесь, что $21=1 (Hard Limits включены)!")
        self.log("   Если $21=0, концевик НЕ будет останавливать движение.\n")
        self._send_raw('$$', timeout=5.0)
        
        self.log("\n📋 Подготовка системы...")
        self._send_raw('$X', timeout=self.timeout_unlock)
        time.sleep(0.5)
        
        # ШАГ 1: -X
        self.log(f"\n{'='*50}")
        self.log("🏠 ШАГ 1: Движение в -X (к левому концевику) + установка X=0")
        self.log(f"{'='*50}")
        if not self._move_to_endstop_and_pull_off('X', '-', self.speed_x):
            self.log("\n❌ ШАГ 1 НЕ УДАЛСЯ. Остановка.")
            return False
        
        if not self._set_axis_zero('X'):
            self.log("\n❌ Не удалось установить X=0. Остановка.")
            return False
        
        time.sleep(0.5)
        
        # ШАГ 2: -Z
        self.log(f"\n{'='*50}")
        self.log("🏠 ШАГ 2: Движение в -Z (к нижнему концевику) + установка Z=0")
        self.log(f"{'='*50}")
        if not self._move_to_endstop_and_pull_off('Z', '-', self.speed_z):
            self.log("\n❌ ШАГ 2 НЕ УДАЛСЯ. Остановка.")
            return False
        
        if not self._set_axis_zero('Z'):
            self.log("\n❌ Не удалось установить Z=0. Остановка.")
            return False
        
        self.log(f"\n{'='*60}")
        self.log("✅ ХОМИНГ ЗАВЕРШЁН УСПЕШНО")
        self.log(f"{'='*60}")
        self.log("📍 Текущие координаты:")
        self.log("   • X=0 (левый концевик)")
        self.log("   • Z=0 (нижний концевик)")
        
        self.status = "Idle"
        return True
    
    def _is_motion_command(self, cmd: str) -> bool:
        """Проверяет, является ли команда командой движения"""
        cmd_upper = cmd.upper().strip()
        # G0, G1, G2, G3 — это команды движения
        # Важно: проверяем с пробелом или сразу после буквы, чтобы не спутать с G90/G91
        for prefix in ['G0 ', 'G1 ', 'G2 ', 'G3 ', 'G0\t', 'G1\t', 'G2\t', 'G3\t']:
            if cmd_upper.startswith(prefix):
                return True
        return False
    
    def _is_mode_command(self, cmd: str) -> bool:
        """Проверяет, является ли команда командой смены режима (G90/G91)"""
        cmd_upper = cmd.upper().strip()
        return cmd_upper in ('G90', 'G91')
    
    def execute_sequence(self, gcode_list: List[str]) -> bool:
        """
        Выполнение последовательности G-code команд.
        
        Логика:
        - Команды движения (G0/G1/G2/G3): отправить → ждать ok → ждать Idle
        - Команды паузы (G4): отправить → ждать ok → ждать Idle (GRBL сам выполнит паузу)
        - Команды режима (G90/G91): отправить → ждать ok (мгновенные, не ждём Idle)
        - Остальные команды: отправить → ждать ok
        """
        self.log("\n" + "="*50)
        self.log("🚀 ВЫПОЛНЕНИЕ ПОСЛЕДОВАТЕЛЬНОСТИ G-CODE")
        self.log("="*50)
        
        total = len([c for c in gcode_list if not c.startswith(';') and c.strip()])
        current = 0
        
        for cmd in gcode_list:
            if cmd.startswith(';') or not cmd.strip():
                continue
            
            current += 1
            self.log(f"\n  [{current}/{total}] Команда: {cmd}")
            
            # Отправляем команду и ждём 'ok'
            if not self._send_raw(cmd, timeout=self.timeout_command):
                self.log(f"  ❌ Команда не принята: {cmd}")
                return False
            
            # Команды режима (G90/G91) — мгновенные, не ждём завершения
            if self._is_mode_command(cmd):
                self.log(f"  ✅ Режим изменён")
                continue
            
            # Команды движения (G0/G1/G2/G3) и паузы (G4) — ждём завершения
            if self._is_motion_command(cmd) or cmd.upper().strip().startswith('G4'):
                status = self._wait_for_motion_complete(timeout=120.0)
                
                if status == 'Idle':
                    self.log(f"  ✅ Команда выполнена")
                elif status == 'Alarm':
                    self.log(f"  🚨 Сработал концевик или ошибка!")
                    return False
                else:
                    self.log(f"  ❌ Неожиданный статус: {status}")
                    return False
            else:
                # Остальные команды ($-команды и т.д.) — просто ok
                self.log(f"  ✅ Команда выполнена")
        
        self.log("\n" + "="*50)
        self.log("✅ ПОСЛЕДОВАТЕЛЬНОСТЬ ВЫПОЛНЕНА УСПЕШНО")
        self.log("="*50 + "\n")
        return True
    
    def emergency_stop(self):
        """Мгновенная аварийная остановка (Аборт всех команд)"""
        if self.demo_mode:
            self.log("🚨 [ДЕМО] АВАРИЙНАЯ ОСТАНОВКА!")
            return True
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.write(b'\x18')
            self.log("🚨 ОТПРАВЛЕНА КОМАНДА АВАРИЙНОЙ ОСТАНОВКИ (Ctrl+X)")
            self.status = "Alarm"
            return True
        return False