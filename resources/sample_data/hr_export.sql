-- Synthetic dump (FAKE DATA)
PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;
DROP TABLE IF EXISTS employees;
CREATE TABLE employees (emp_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, department TEXT, note TEXT);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1001','Asha Testperson','Sales',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1002','Ravi Sampleton','Sales','O''Brien-style quote');
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1003','Mei Demoworth','Support',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1004','Luis Fakeman','Support',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1005','Zoe Placeholder','Quality',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1006','Omar Mockridge','Quality',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1007','Nina Syntheta','Sales',NULL);
INSERT INTO employees (emp_id, full_name, department, note) VALUES ('E1008','Tomas Exampleby','Support',NULL);
DROP TABLE IF EXISTS kpi_results;
CREATE TABLE kpi_results (id INTEGER PRIMARY KEY, emp_id TEXT, period TEXT, target REAL, actual REAL);
INSERT INTO kpi_results VALUES (1,'E1001','2026-01',100.0,80.5),
(2,'E1002','2026-02',100.0,82.5),
(3,'E1003','2026-03',100.0,84.5),
(4,'E1004','2026-01',100.0,86.5),
(5,'E1005','2026-02',100.0,88.5),
(6,'E1006','2026-03',100.0,90.5),
(7,'E1007','2026-01',100.0,92.5),
(8,'E1008','2026-02',100.0,94.5),
(9,'E1001','2026-03',100.0,96.5),
(10,'E1002','2026-01',100.0,98.5),
(11,'E1003','2026-02',100.0,100.5),
(12,'E1004','2026-03',100.0,102.5);
COMMIT;
