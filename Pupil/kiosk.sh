#!/bin/bash
export DISPLAY=:0
export PATIENTS_API_URL='http://127.0.0.1:3000/api/patients'
cd /home/parag/Pupil
/usr/bin/python3 savegraph.py
