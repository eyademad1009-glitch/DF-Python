[app]
title = DF Python
package.name = dfpython
package.domain = org.df
source.dir = .
source.include_exts = py
version = 0.2
requirements = python3,kivy==2.3.0,pygments,arabic-reshaper,python-bidi,requests,urllib3,idna,certifi,charset-normalizer,openssl,six
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 21
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
