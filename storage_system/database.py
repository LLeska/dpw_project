"""
Модуль работы с базой данных SQLite
"""
import sqlite3
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from config import Config


class Database:
    def __init__(self, db_path: str = Config.DATABASE_PATH):
        self.db_path = db_path
        self.init_db()
    
    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn
    
    def init_db(self):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS cells (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row INTEGER NOT NULL,
                col INTEGER NOT NULL,
                x_coord REAL NOT NULL,
                z_coord REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'free',
                package_id TEXT,
                registered_at TIMESTAMP,
                UNIQUE(row, col)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS packages (
                id TEXT PRIMARY KEY,
                cell_id INTEGER,
                weight REAL,
                dimensions TEXT,
                registered_at TIMESTAMP NOT NULL,
                retrieved_at TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'stored',
                FOREIGN KEY (cell_id) REFERENCES cells(id)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS operations_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP NOT NULL,
                operation_type TEXT NOT NULL,
                cell_id INTEGER,
                package_id TEXT,
                status TEXT NOT NULL,
                details TEXT
            )
        ''')
        
        conn.commit()
        
        cursor.execute('SELECT COUNT(*) FROM cells')
        if cursor.fetchone()[0] == 0:
            self._init_cells(cursor)
        
        conn.commit()
        conn.close()
    
    def _init_cells(self, cursor):
        for row in range(Config.GRID_ROWS):
            for col in range(Config.GRID_COLS):
                x = Config.OFFSET_X + (col * Config.CELL_WIDTH)
                z = Config.OFFSET_Z + (row * Config.CELL_HEIGHT)
                cursor.execute('''
                    INSERT INTO cells (row, col, x_coord, z_coord, status)
                    VALUES (?, ?, ?, ?, 'free')
                ''', (row, col, x, z))
    
    def get_all_cells(self) -> List[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM cells ORDER BY row, col')
        cells = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return cells
    
    def get_cell_by_id(self, cell_id: int) -> Optional[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM cells WHERE id = ?', (cell_id,))
        cell = cursor.fetchone()
        conn.close()
        return dict(cell) if cell else None
    
    def register_package(self, cell_id: int, package_id: str, weight: float = 0.0, 
                        dimensions: str = "0x0x0") -> Tuple[bool, str]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT status FROM cells WHERE id = ?', (cell_id,))
            cell = cursor.fetchone()
            
            if not cell:
                return False, "Ячейка не найдена"
            if cell['status'] == 'occupied':
                return False, "Ячейка уже занята"
            if weight > Config.MAX_PACKAGE_WEIGHT:
                return False, f"Превышена максимальная масса ({Config.MAX_PACKAGE_WEIGHT} кг)"
            
            cursor.execute('''
                UPDATE cells 
                SET status = 'occupied', package_id = ?, registered_at = ?
                WHERE id = ?
            ''', (package_id, datetime.now(), cell_id))
            
            cursor.execute('''
                INSERT INTO packages (id, cell_id, weight, dimensions, registered_at, status)
                VALUES (?, ?, ?, ?, ?, 'stored')
            ''', (package_id, cell_id, weight, dimensions, datetime.now()))
            
            self._log_operation(cursor, 'REGISTER', cell_id, package_id, 'success', 
                              f'Вес: {weight}кг, Габариты: {dimensions}')
            
            conn.commit()
            return True, "Посылка успешно зарегистрирована"
        except Exception as e:
            conn.rollback()
            return False, f"Ошибка регистрации: {str(e)}"
        finally:
            conn.close()
    
    def retrieve_package(self, cell_id: int) -> Tuple[bool, str, Optional[str]]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT * FROM cells WHERE id = ?', (cell_id,))
            cell = cursor.fetchone()
            
            if not cell:
                return False, "Ячейка не найдена", None
            if cell['status'] == 'free':
                return False, "Ячейка пуста", None
            
            package_id = cell['package_id']
            
            cursor.execute('''
                UPDATE cells 
                SET status = 'free', package_id = NULL, registered_at = NULL
                WHERE id = ?
            ''', (cell_id,))
            
            cursor.execute('''
                UPDATE packages 
                SET status = 'retrieved', retrieved_at = ?
                WHERE id = ?
            ''', (datetime.now(), package_id))
            
            self._log_operation(cursor, 'RETRIEVE', cell_id, package_id, 'success', 
                              'Посылка выдана в зону загрузки')
            
            conn.commit()
            return True, f"Посылка {package_id} выдана", package_id
        except Exception as e:
            conn.rollback()
            return False, f"Ошибка выдачи: {str(e)}", None
        finally:
            conn.close()
    
    def _log_operation(self, cursor, operation_type: str, cell_id: int, 
                      package_id: str, status: str, details: str = ""):
        cursor.execute('''
            INSERT INTO operations_log (timestamp, operation_type, cell_id, package_id, status, details)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (datetime.now(), operation_type, cell_id, package_id, status, details))
    
    def get_operations_log(self, limit: int = 100) -> List[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM operations_log ORDER BY timestamp DESC LIMIT ?', (limit,))
        logs = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return logs
    
    def get_system_stats(self) -> Dict:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT COUNT(*) FROM cells WHERE status = "free"')
        free_cells = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM cells WHERE status = "occupied"')
        occupied_cells = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM packages')
        total_packages = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM operations_log')
        total_operations = cursor.fetchone()[0]
        
        conn.close()
        
        return {
            'free_cells': free_cells,
            'occupied_cells': occupied_cells,
            'total_cells': free_cells + occupied_cells,
            'total_packages': total_packages,
            'total_operations': total_operations
        }