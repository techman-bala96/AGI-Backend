"""
Fine-tune YOLOv8 for event-specific classes (cake, mandap, stage, garland, etc.).
Expects dataset in YOLO format: dataset/data.yaml with paths to train/val images and labels.
Run from backend: python -m scripts.train_yolo_event [--data path/to/data.yaml] [--epochs 50]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    parser = argparse.ArgumentParser(description="Fine-tune YOLOv8 for event album object detection")
    parser.add_argument("--data", default="dataset/data.yaml", help="Path to YOLO data.yaml")
    parser.add_argument("--epochs", type=int, default=50, help="Training epochs")
    parser.add_argument("--imgsz", type=int, default=640, help="Image size")
    parser.add_argument("--batch", type=int, default=16, help="Batch size")
    parser.add_argument("--model", default="yolov8x.pt", help="Base model (yolov8n/s/m/l/x)")
    parser.add_argument("--out", default="runs/event_yolo", help="Output dir")
    args = parser.parse_args()

    try:
        from ultralytics import YOLO
    except ImportError:
        print("Install ultralytics: pip install ultralytics")
        return 1

    if not os.path.isfile(args.data):
        print(f"Data file not found: {args.data}")
        print("Create a YOLO-format dataset with data.yaml pointing to train/val images and labels.")
        print("Example classes: cake, mandap, stage, garland, idol, group_photo, dining")
        return 1

    model = YOLO(args.model)
    model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        project=args.out,
        name="train",
    )
    print(f"Model saved to {args.out}/train/weights/best.pt")
    return 0


if __name__ == "__main__":
    exit(main())
