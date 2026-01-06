[app]
title = Test App
package.name = testapp
package.domain = org.test

source.dir = .
source.include_exts = py,png,jpg,kv,atlas

version = 0.1
requirements = python3,kivy==2.3.1,cython==0.29.37,lamineml

orientation = portrait
fullscreen = 0
android.archs = armeabi-v7a
android.api = 33
android.minapi = 21
android.ndk = 25b
android.sdk = 33

# iOS specific
ios.kivy_ios_url = https://github.com/kivy/kivy-ios
ios.kivy_ios_branch = master
ios.ios_deploy_url = https://github.com/phonegap/ios-deploy
ios.ios_deploy_branch = 1.12.2

[buildozer]
log_level = 2
