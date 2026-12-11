-- Activity minutes per employee, day and activity type from standard SAP Business One tables.
-- Dialect: SAP HANA (SQLScript). Template: not executed by the tests.
--
-- Tables (standard SAP B1, no user-defined fields):
--   OCLG  activities (one row per activity; start/end date and time, assigned employee)
--   OHEM  employees master data
--   OCLT  activity types
--   OCLS  activity subjects
--
-- What to adapt:
--   * how an "area" (LAB / GRH / NUR) is derived: here from the activity type name prefix; many
--     installations keep it in a user-defined field or in the subject instead;
--   * how absences are recorded (here: an activity type named 'ABSENTEEISM');
--   * the time columns: BeginTime / ENDTime are integers in HHMM format in most versions; check
--     yours and whether activities can cross midnight;
--   * the employee link: AttendEmpl (employee) vs AttendUser (user) depending on how activities
--     are assigned.

DO BEGIN
    DECLARE date_from DATE := '2026-11-01';
    DECLARE date_to   DATE := '2026-11-30';

    activities = SELECT
            A."ClgCode"                                   AS activity_id,
            A."Recontact"                                 AS activity_date,
            A."AttendEmpl"                                AS employee_id,
            E."firstName" || ' ' || E."lastName"          AS operator,
            T."Name"                                      AS activity_type,
            S."Name"                                      AS subject,
            -- HHMM integers -> minutes since midnight
            (FLOOR(A."ENDTime" / 100) * 60 + MOD(A."ENDTime", 100))
              - (FLOOR(A."BeginTime" / 100) * 60 + MOD(A."BeginTime", 100)) AS minutes
        FROM OCLG A
        INNER JOIN OHEM E ON E."empID" = A."AttendEmpl"
        LEFT JOIN OCLT T ON T."Code" = A."CntctType"
        LEFT JOIN OCLS S ON S."Code" = A."CntctSbjct"
        WHERE A."Recontact" BETWEEN :date_from AND :date_to
          AND A."inactive" = 'N';

    SELECT
        activity_date                                     AS "date",
        employee_id,
        operator,
        activity_type                                     AS activity,
        CASE
            WHEN activity_type = 'ABSENTEEISM'  THEN ''
            WHEN activity_type LIKE 'LAB%'      THEN 'LAB'
            WHEN activity_type LIKE 'GRH%'      THEN 'GRH'
            WHEN activity_type LIKE 'NUR%'      THEN 'NUR'
            ELSE 'UNMAPPED'
        END                                               AS area,
        SUM(minutes)                                      AS minutes
    FROM :activities
    WHERE minutes > 0
    GROUP BY activity_date, employee_id, operator, activity_type
    ORDER BY activity_date, employee_id, activity_type;
END;
