"""
Скрипт программного хоминга по осям X и Z с двумя концевиками на каждой оси.

Правильный порядок движения:
Ось X:
  1. +X до правого концевика
  2. Отъезд на 2 мм в -X
  3. -X до левого концевика
  4. Отъезд на 2 мм в +X
  5. Установка X=0

Ось Z:
  1. +Z до верхнего концевика
  2. Отъезд на 2 мм в -Z
  3. -Z до нижнего концевика
  4. Отъезд на 2 мм в +Z
  5. Установка Z=0

КРИТИЧЕСКИ ВАЖНО: Перед запуском убедитесь, что в GRBL включены Hard Limits:
    $$  ->  найдите $21  ->  должно быть $21=1
    Если $21=0, включите:  $21=1

Использование:
    python home_xz.py              # Реальный хоминг
    python home_xz.py --dry-run    # Только показать команды, без движения
    python home_xz.py --port COM5  # Указать другой COM-порт
    python home_xz.py --check      # Только проверить настройки GRBL
"""

import serial
import time
import argparse
import sys
from typing import Optional


# ==========================================
# НАСТРОЙКИ КОМ-ПОРТА
# ==========================================
SERIAL_PORT = 'COM11'
BAUD_RATE = 115200
TIMEOUT_SERIAL = 2


# ==========================================
# СКОРОСТИ ДВИЖЕНИЯ (мм/мин)
# ==========================================

# Скорости движения к концевикам
SPEED_X_POS = 2000
SPEED_X_NEG = 2000
SPEED_Z_POS = 350
SPEED_Z_NEG = 350

# Скорости отъезда от концевика (раздельные для каждой оси)
PULL_OFF_SPEED_X = 800
PULL_OFF_SPEED_Z = 400


# ==========================================
# ПАРАМЕТРЫ ХОМИНГА
# ==========================================
HOME_DISTANCE = 600
PULL_OFF_DISTANCE = 3


# ==========================================
# ТАЙМАУТЫ (секунды)
# ==========================================
TIMEOUT_COMMAND = 10.0
TIMEOUT_HOMING = 120.0
TIMEOUT_UNLOCK = 5.0
TIMEOUT_STATUS_POLL = 0.0001


class HomingController:
    """Контроллер для программного хоминга осей X и Z"""

    def __init__(self, port: str, baud: int, dry_run: bool = False, verbose: bool = True):
        self.port = port
        self.baud = baud
        self.dry_run = dry_run
        self.verbose = verbose
        self.serial_conn: Optional[serial.Serial] = None
        self.connected = False

    def log(self, message: str):
        if self.verbose:
            print(message)

    def connect(self) -> bool:
        if self.dry_run:
            self.log("🎭 [DRY RUN] Подключение пропущено")
            self.connected = True
            return True

        try:
            self.log(f"🔌 Подключение к {self.port} на скорости {self.baud}...")
            self.serial_conn = serial.Serial(self.port, self.baud, timeout=TIMEOUT_SERIAL)
            time.sleep(2)

            self.serial_conn.write(b'\r\n\r\n')
            time.sleep(1)
            while self.serial_conn.in_waiting:
                line = self.serial_conn.readline().decode('utf-8').strip()
                if line:
                    self.log(f"  📥 Начальный ответ: {line}")

            self.connected = True
            self.log("✅ Подключено к Arduino")
            return True
        except Exception as e:
            self.log(f"❌ Ошибка подключения: {e}")
            return False

    def disconnect(self):
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
        self.connected = False
        self.log("🔌 Отключено от Arduino")

    def _clear_buffer(self):
        """Очистка входного буфера от мусора"""
        if self.dry_run or not self.serial_conn:
            return
        time.sleep(0.1)
        while self.serial_conn.in_waiting:
            self.serial_conn.readline()

    def send_command(self, command: str, timeout: float = TIMEOUT_COMMAND) -> bool:
        """Отправка команды и ожидание ответа 'ok'"""
        if self.dry_run:
            self.log(f"  📤 [DRY RUN] {command}")
            time.sleep(0.1)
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
                    self.log(f"  ⚠️ Ошибка GRBL: {response}")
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
            return False

    def get_status(self) -> str:
        """Запрос текущего статуса GRBL через '?'"""
        if self.dry_run:
            return 'Idle'

        try:
            self.serial_conn.write(b'?')
            time.sleep(0.2)

            while self.serial_conn.in_waiting:
                line = self.serial_conn.readline().decode('utf-8').strip()
                if line.startswith('<'):
                    if self.verbose:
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

    def wait_for_motion_complete(self, timeout: float = TIMEOUT_HOMING) -> str:
        """Ждёт завершения движения, читает ALARM из Serial"""
        if self.dry_run:
            self.log("  🎭 [DRY RUN] Ожидание завершения движения (симуляция)...")
            return 'Alarm'

        self.log(f"  ⏳ Ожидание завершения движения (таймаут: {timeout:.0f} сек)...")
        start_time = time.time()
        last_status = 'Unknown'

        while time.time() - start_time < timeout:
            while self.serial_conn.in_waiting:
                try:
                    line = self.serial_conn.readline().decode('utf-8').strip()
                    if not line:
                        continue

                    if self.verbose:
                        self.log(f"  📥 Serial: {line}")

                    if line.startswith('ALARM'):
                        self.log("     🚨 Получен ALARM от GRBL!")
                        return 'Alarm'

                    if line.startswith('<'):
                        if '<Idle' in line:
                            return 'Idle'
                        elif '<Alarm' in line:
                            return 'Alarm'
                except Exception as e:
                    self.log(f"  ⚠️ Ошибка чтения Serial: {e}")

            status = self.get_status()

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

            time.sleep(TIMEOUT_STATUS_POLL)

        self.log(f"  ❌ Тайм-аут ожидания завершения движения ({timeout:.0f} сек)")
        return 'Timeout'

    def send_raw(self, data: bytes):
        if self.dry_run:
            self.log(f"  📤 [DRY RUN] RAW: {data}")
            return
        try:
            self.log(f"  📤 Отправка RAW: {data}")
            self.serial_conn.write(data)
        except Exception as e:
            self.log(f"  ❌ Ошибка отправки raw: {e}")

    def check_grbl_settings(self):
        """Проверка критических настроек GRBL"""
        self.log("\n🔍 Проверка настроек GRBL...")
        self.log("⚠️  КРИТИЧЕСКИ ВАЖНО: убедитесь, что $21=1 (Hard Limits включены)!")
        self.log("   Если $21=0, концевик НЕ будет останавливать движение.\n")
        self.send_command('$$', timeout=5.0)

    def reset_alarm(self) -> bool:
        """Сброс ALARM с двойной попыткой"""
        self.log("   Пробуем разблокировку ($X)...")

        if self.send_command('$X', timeout=TIMEOUT_UNLOCK):
            self.log("   ✅ Система разблокирована")
            return True

        self.log("   ⚠️ Первый $X не сработал, пробуем Ctrl+X...")
        self.send_raw(b'\x18')
        time.sleep(0.1)
        self._clear_buffer()

        self.log("   Повторная попытка $X...")
        if self.send_command('$X', timeout=TIMEOUT_UNLOCK):
            self.log("   ✅ Система разблокирована после Ctrl+X")
            return True

        self.log("   ❌ Не удалось разблокировать систему")
        return False

    def move_to_endstop_and_pull_off(self, axis: str, direction: str, speed: int, pull_off_speed: int) -> bool:
        """
        Движение к концевику + отъезд с отключением Hard Limits.
        
        Args:
            axis: 'X' или 'Z'
            direction: '+' или '-' (направление к концевику)
            speed: скорость движения к концевику (мм/мин)
            pull_off_speed: скорость отъезда от концевика (мм/мин)
        """
        reverse_dir = '-' if direction == '+' else '+'
        
        self.log(f"   Движение к концевику {axis}{direction} на {HOME_DISTANCE} мм (скорость: {speed} мм/мин)...")
        
        # Явно устанавливаем относительные координаты
        if not self.send_command('G91'):
            return False
        
        # Движение к концевику
        cmd = f"G1 {axis}{direction}{HOME_DISTANCE} F{speed}"
        if not self.send_command(cmd, timeout=TIMEOUT_COMMAND):
            self.log("   ❌ Команда не принята GRBL")
            return False
        
        # Ждём срабатывания концевика
        final_status = self.wait_for_motion_complete(timeout=TIMEOUT_HOMING)
        
        if final_status != 'Alarm':
            if final_status == 'Idle':
                self.log(f"   ⚠️ Концевик {axis}{direction} НЕ сработал!")
                self.log(f"   Платформа проехала {HOME_DISTANCE} мм без остановки.")
            else:
                self.log(f"   ❌ Неожиданный статус: {final_status}")
            self.log("   ПРОВЕРЬТЕ: $21=1 (Hard Limits включены)?")
            return False
        
        self.log(f"   ✅ Концевик {axis}{direction} сработал (ALARM)")
        
        # Разблокировка
        if not self.reset_alarm():
            return False
        
        # ⚠️ КРИТИЧЕСКИ ВАЖНО: Отключаем Hard Limits перед отъездом!
        self.log("   ⚠️ Отключение Hard Limits ($21=0) для отъезда...")
        if not self.send_command('$21=0', timeout=TIMEOUT_UNLOCK):
            self.log("   ❌ Не удалось отключить Hard Limits")
            return False
        
        # Отъезд от концевика с ПОВТОРНЫМИ попытками
        max_pull_attempts = 3
        pull_distance = PULL_OFF_DISTANCE
        
        for attempt in range(1, max_pull_attempts + 1):
            self.log(f"   Попытка {attempt}/{max_pull_attempts}: отъезд на {pull_distance} мм в сторону {axis}{reverse_dir} (скорость: {pull_off_speed} мм/мин)...")
            
            # Явно устанавливаем относительные координаты (GRBL сбросил после ALARM)
            if not self.send_command('G91'):
                return False
            
            if not self.send_command(
                f"G1 {axis}{reverse_dir}{pull_distance} F{pull_off_speed}",
                timeout=TIMEOUT_COMMAND
            ):
                self.log("   ❌ Не удалось отъехать от концевика")
                return False
            
            # Ждём завершения отъезда
            pull_status = self.wait_for_motion_complete(timeout=10.0)
            if pull_status != 'Idle':
                self.log(f"   ⚠️ Неожиданный статус после отъезда: {pull_status}")
                return False
            
            # Проверяем состояние концевиков через ?
            self.log("   Проверка состояния концевиков...")
            status_line = self.get_status_raw()
            
            if status_line and f'Pn:{axis}' in status_line:
                self.log(f"   ⚠️ Концевик {axis} всё ещё нажат! Отъезжаем ещё...")
                pull_distance += 10
                continue
            else:
                self.log(f"   ✅ Концевик {axis} отпущен")
                break
        else:
            self.log(f"   ❌ Не удалось отъехать от концевика после {max_pull_attempts} попыток")
            return False
        
        # ⚠️ Включаем Hard Limits обратно!
        self.log("   ✅ Включение Hard Limits обратно ($21=1)...")
        if not self.send_command('$21=1', timeout=TIMEOUT_UNLOCK):
            self.log("   ⚠️ Не удалось включить Hard Limits (продолжаем)")
        
        self.log(f"   ✅ Отъезд завершён")
        return True
    
    def get_status_raw(self) -> str:
        """Получить сырую строку статуса GRBL"""
        if self.dry_run:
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

    def set_axis_zero(self, axis: str):
        """Установка нуля для оси"""
        self.log(f"   Установка {axis}=0...")
        
        # Переключаемся в абсолютные координаты
        if not self.send_command('G90'):
            return False
        
        axis_num = {'X': 1, 'Y': 2, 'Z': 3}[axis]
        if not self.send_command(f"G10 L20 P{axis_num} {axis}0"):
            return False
        
        self.log(f"   ✅ {axis}=0 установлен")
        return True

    def run_full_homing(self) -> bool:
        self.log("\n" + "="*60)
        self.log("🚀 ЗАПУСК ХОМИНГА ПО ОСЯМ X и Z")
        self.log("="*60)

        if not self.connect():
            return False

        try:
            self.check_grbl_settings()

            self.log("\n📋 Подготовка системы...")
            self.send_command('$X', timeout=TIMEOUT_UNLOCK)
            time.sleep(0.5)

            # ===== ОСЬ X =====

            # ШАГ 2: -X до левого концевика + установка X=0
            self.log(f"\n{'='*50}")
            self.log("🏠 ШАГ 2: Движение в -X (к левому концевику) + установка X=0")
            self.log(f"{'='*50}")
            if not self.move_to_endstop_and_pull_off('X', '-', SPEED_X_NEG, PULL_OFF_SPEED_X):
                self.log("\n❌ ШАГ 2 НЕ УДАЛСЯ. Остановка.")
                return False
            
            if not self.set_axis_zero('X'):
                self.log("\n❌ Не удалось установить X=0. Остановка.")
                return False

            time.sleep(0.5)

            # ===== ОСЬ Z =====

            # ШАГ 4: -Z до нижнего концевика + установка Z=0
            self.log(f"\n{'='*50}")
            self.log("🏠 ШАГ 4: Движение в -Z (к нижнему концевику) + установка Z=0")
            self.log(f"{'='*50}")
            if not self.move_to_endstop_and_pull_off('Z', '-', SPEED_Z_NEG, PULL_OFF_SPEED_Z):
                self.log("\n❌ ШАГ 4 НЕ УДАЛСЯ. Остановка.")
                return False
            
            if not self.set_axis_zero('Z'):
                self.log("\n❌ Не удалось установить Z=0. Остановка.")
                return False

            # Финал
            self.log(f"\n{'='*60}")
            self.log("✅ ХОМИНГ ЗАВЕРШЁН УСПЕШНО")
            self.log(f"{'='*60}")
            self.log("📍 Текущие координаты:")
            self.log("   • X=0 (левый концевик)")
            self.log("   • Z=0 (нижний концевик)")

            return True

        except KeyboardInterrupt:
            self.log("\n\n🛑 Прервано пользователем (Ctrl+C)")
            return False
        finally:
            self.disconnect()


def main():
    parser = argparse.ArgumentParser(description='Хоминг осей X и Z с двумя концевиками')
    parser.add_argument('--dry-run', action='store_true',
                       help='Показать команды без реального движения')
    parser.add_argument('--port', default=SERIAL_PORT,
                       help=f'COM-порт (по умолчанию: {SERIAL_PORT})')
    parser.add_argument('--no-verbose', action='store_true',
                       help='Отключить подробное логирование')
    parser.add_argument('--check', action='store_true',
                       help='Только проверить настройки GRBL (вывести $$)')
    args = parser.parse_args()

    controller = HomingController(
        port=args.port,
        baud=BAUD_RATE,
        dry_run=args.dry_run,
        verbose=not args.no_verbose
    )

    if args.check:
        if controller.connect():
            controller.check_grbl_settings()
            controller.disconnect()
        sys.exit(0)

    success = controller.run_full_homing()
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()