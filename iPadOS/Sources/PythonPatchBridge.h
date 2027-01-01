#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN
@interface PythonPatchBridge : NSObject
+ (nullable NSData *)importArchive:(NSData *)data error:(NSError **)error;
+ (nullable NSData *)moduleCatalog:(NSData *)data error:(NSError **)error;
+ (nullable NSData *)decodePatch:(NSData *)data error:(NSError **)error;
+ (nullable NSData *)editPatch:(NSData *)data error:(NSError **)error;
+ (nullable NSData *)exportBank:(NSData *)data error:(NSError **)error;
@end
NS_ASSUME_NONNULL_END
