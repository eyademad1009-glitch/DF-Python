[app]
title = DF Python
package.name = dfpython
package.domain = org.df
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 0.2
requirements = python3==3.11.5,hostpython3==3.11.5,kivy==2.3.0,pygments,arabic-reshaper,python-bidi==0.4.2,six,requests,urllib3,idna,certifi,charset-normalizer,openssl,pyjnius
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
