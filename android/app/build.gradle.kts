plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Firma release desde variables de entorno (secretos de CI o entorno local).
// Si falta alguna, el build release queda sin firmar y CI compila debug.
val keystoreFile: String? = System.getenv("KEYSTORE_FILE")?.takeIf { it.isNotBlank() }
val keystorePassword: String? = System.getenv("KEYSTORE_PASSWORD")?.takeIf { it.isNotBlank() }
val keyAlias: String? = System.getenv("KEY_ALIAS")?.takeIf { it.isNotBlank() }
val keyPassword: String? = System.getenv("KEY_PASSWORD")?.takeIf { it.isNotBlank() }
val hasSigning = keystoreFile != null && keystorePassword != null && keyAlias != null && keyPassword != null

android {
    namespace = "es.tejelonsos.notas"
    compileSdk = 35

    defaultConfig {
        applicationId = "es.tejelonsos.notas"
        minSdk = 30
        targetSdk = 35
        versionCode = 3
        versionName = "1.2"
    }

    if (hasSigning) {
        signingConfigs {
            create("release") {
                storeFile = file(keystoreFile!!)
                storePassword = keystorePassword
                this.keyAlias = keyAlias
                this.keyPassword = keyPassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            if (hasSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        debug {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

// Sin dependencias: solo framework de Android (Activity, WebView, BiometricPrompt nativo).
dependencies {
}
