[app]
title = PyraCode
package.name = pyracode
package.domain = org.df
source.dir = .
source.include_exts = py
icon.filename = %(source.dir)s/icon.png
presplash.filename = %(source.dir)s/icon.png
android.presplash_color = #111A2B
version = 2.4
requirements = python3==3.11.5,hostpython3==3.11.5,kivy==2.3.0,pygments,arabic-reshaper,python-bidi==0.4.2,six,requests,urllib3,idna,certifi,charset-normalizer,openssl,pip
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,FOREGROUND_SERVICE,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,MANAGE_EXTERNAL_STORAGE
services = Runner:service.py:foreground:sticky
android.api = 33
android.minapi = 24
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
