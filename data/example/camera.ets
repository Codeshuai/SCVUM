import { camera } from '@kit.CameraKit';

@Entry
@Component
struct CameraDemoPage {
  @State selectedCameraInfo: string = 'Ready';

  selectDefaultBackCamera(): camera.CameraPosition {
    const cameraPositions: Array<camera.CameraPosition> = [
      camera.CameraPosition.CAMERA_POSITION_UNSPECIFIED,
      camera.CameraPosition.CAMERA_POSITION_BACK,
      camera.CameraPosition.CAMERA_POSITION_FRONT,
      camera.CameraPosition.CAMERA_POSITION_FOLD_INNER
    ];
    return cameraPositions[1];
  }

  build() {
    Column() {
      Text(this.selectedCameraInfo)
        .fontSize(18)
        .margin(12)
      Button('Select Camera')
        .onClick(() => {
          const pos = this.selectDefaultBackCamera();
          this.selectedCameraInfo = `Camera Position: ${pos}`;
        })
    }
    .width('100%')
    .height('100%')
  }
}
