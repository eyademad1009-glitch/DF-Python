[app]
title = DF Python 0.7
package.name = dfpython
package.domain = org.df
source.dir = .
source.include_exts = py
version = 0.7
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
