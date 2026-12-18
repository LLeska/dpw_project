"""
Генератор G-кода для управления платформой
Вариант B: выдвижной + подъёмный механизм
Ось Y — только относительные движения (G91/G90).
Оси X и Z — абсолютные (хомятся при старте).
Порядок подходов: X → Z → Y (горизонталь до вертикали, потом выдвижение).
"""
from config import Config


class GCodeGenerator:
    def __init__(self):
        self.cell_width = Config.CELL_WIDTH
        self.cell_height = Config.CELL_HEIGHT
        self.offset_x = Config.OFFSET_X
        self.offset_z = Config.OFFSET_Z

        self.speed_x = Config.TRAVEL_SPEED_X
        self.speed_z = Config.TRAVEL_SPEED_Z
        self.speed_y = Config.EXTRACT_SPEED_Y
        self.speed_lift = Config.LIFT_SPEED

        self.extract_distance = Config.EXTRACT_DISTANCE
        self.lift_distance = Config.LIFT_DISTANCE

        self.drop_off_x = Config.DROP_OFF_X
        self.drop_off_z = Config.DROP_OFF_Z

        self._last_x = None
        self._last_z = None
        self._tolerance = 0.05

    def get_cell_coords(self, row: int, col: int) -> tuple:
        x = self.offset_x + (col * self.cell_width)
        z = self.offset_z + (row * self.cell_height)
        return x, z

    def reset_position_cache(self):
        self._last_x = None
        self._last_z = None

    def set_known_position(self, x: float = None, z: float = None):
        """Установить достоверную позицию (например, после хоминга: X=0, Z=0)."""
        if x is not None:
            self._last_x = x
        if z is not None:
            self._last_z = z

    # ---------- Подход к ячейке: X, затем Z ----------

    def move_to_cell(self, row: int, col: int) -> list:
        x, z = self.get_cell_coords(row, col)
        cmds = [f"; --- Перемещение к ячейке [Ряд:{row}, Столбец:{col}] (X→Z) ---"]

        need_x = self._last_x is None or abs(self._last_x - x) > self._tolerance
        need_z = self._last_z is None or abs(self._last_z - z) > self._tolerance

        if need_x:
            cmds.append(f"G1 X{x:.2f} F{self.speed_x}")
            self._last_x = x
        if need_z:
            cmds.append(f"G1 Z{z:.2f} F{self.speed_z}")
            self._last_z = z

        return cmds

    # ---------- Подход к drop-off: X, затем Z ----------

    def move_to_drop_off(self) -> list:
        """
        Возврат в зону выдачи: сначала X → drop_off_x, затем Z → drop_off_z + lift_distance.
        Z ставится на lift_distance ВЫШЕ целевой поверхности, чтобы потом
        lower_in_drop_off опустил посылку ровно на drop_off_z.
        Зона выдачи левее всех ячеек (OFFSET_X=186 > DROP_OFF_X=0).
        """
        target_z = self.drop_off_z + self.lift_distance
        cmds = [f"; --- Перемещение в зону выдачи (X={self.drop_off_x:.2f}, Z={target_z:.2f}) (X→Z) ---"]

        need_x = self._last_x is None or abs(self._last_x - self.drop_off_x) > self._tolerance
        need_z = self._last_z is None or abs(self._last_z - target_z) > self._tolerance

        if need_x:
            cmds.append(f"G1 X{self.drop_off_x:.2f} F{self.speed_x}")
            self._last_x = self.drop_off_x
        if need_z:
            cmds.append(f"G1 Z{target_z:.2f} F{self.speed_z}")
            self._last_z = target_z

        return cmds

    # ---------- Относительные движения по Y ----------

    def extend_platform(self) -> list:
        return [
            "; --- Выдвижение платформы под посылку (Y+) ---",
            "G91",
            f"G1 Y{self.extract_distance:.2f} F{self.speed_y}",
            "G90",
            "G4 P0.5"
        ]

    def retract_platform(self) -> list:
        return [
            "; --- Задвижение платформы с посылкой (Y-) ---",
            "G91",
            f"G1 Y-{self.extract_distance:.2f} F{self.speed_y}",
            "G90",
            "G4 P0.3"
        ]

    def extend_in_drop_off(self) -> list:
        return [
            "; --- Выдвижение платформы с посылкой в зоне выдачи (Y+) ---",
            "G91",
            f"G1 Y{self.extract_distance:.2f} F{self.speed_y}",
            "G90",
            "G4 P0.5"
        ]

    def retract_empty(self) -> list:
        return [
            "; --- Задвижение пустой платформы (Y-) ---",
            "G91",
            f"G1 Y-{self.extract_distance:.2f} F{self.speed_y}",
            "G90",
            "G4 P0.3"
        ]

    # ---------- Относительные движения по Z (с обновлением кэша) ----------

    def lift_package(self) -> list:
        if self._last_z is not None:
            self._last_z += self.lift_distance
        return [
            "; --- Подъём посылки (Z+) ---",
            "G91",
            f"G1 Z{self.lift_distance:.2f} F{self.speed_lift}",
            "G90",
            "G4 P0.3"
        ]

    def lower_in_drop_off(self) -> list:
        if self._last_z is not None:
            self._last_z -= self.lift_distance
        return [
            "; --- Опускание посылки на поверхность drop-off (Z-) ---",
            "G91",
            f"G1 Z-{self.lift_distance:.2f} F{self.speed_lift}",
            "G90",
            "G4 P1.0"
        ]

    # ---------- Возврат домой ----------

    def go_home(self) -> list:
        self._last_x = 0.0
        self._last_z = 0.0
        return [
            "; --- Возврат домой (X → Z → Y) ---",
            f"G1 X0 F{self.speed_x}",
            f"G1 Z0 F{self.speed_z}",
            f"G1 Y0 F{self.speed_y}"
        ]

    # ---------- Полная последовательность выдачи ----------

    def generate_retrieve_sequence(self, row: int, col: int) -> list:
        """
        Полная последовательность выдачи посылки.
        Порядок подходов: X → Z → Y.

        1.  К ячейке: X=cell_x, затем Z=cell_z
        2.  Выдвинуть платформу под посылку (Y+)
        3.  Поднять посылку (Z+)
        4.  Задвинуть платформу с посылкой (Y-)
        5.  В зону выдачи: X=drop_off_x, затем Z=drop_off_z+lift
        6.  Выдвинуть платформу с посылкой (Y+)
        7.  Опустить посылку на поверхность (Z- → drop_off_z)
        8.  Задвинуть пустую платформу (Y-)
        """
        commands = []
        commands.extend(self.move_to_cell(row, col))       # X→Z
        commands.extend(self.extend_platform())            # Y+
        commands.extend(self.lift_package())               # Z+ (relative)
        commands.extend(self.retract_platform())           # Y-
        commands.extend(self.move_to_drop_off())           # X→Z
        commands.extend(self.extend_in_drop_off())         # Y+
        commands.extend(self.lower_in_drop_off())          # Z- (relative)
        commands.extend(self.retract_empty())              # Y-
        return commands