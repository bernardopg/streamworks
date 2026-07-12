-keepattributes *Annotation*, Signature, InnerClasses, EnclosingMethod

-keep class kotlinx.serialization.** { *; }
-keepclassmembers class **$$serializer { *; }
-keepclasseswithmembers class com.streamworks.android.catalog.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.streamworks.android.catalog.**$$serializer { *; }
-keepclassmembers class com.streamworks.android.catalog.** {
    *** Companion;
}

-dontwarn org.slf4j.**
-dontwarn org.conscrypt.**
-keep class androidx.media3.** { *; }
-dontwarn androidx.media3.**
